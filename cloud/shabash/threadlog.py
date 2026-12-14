"""One log for each thread: its events in the order they happened, one line each, in
~/.shabash/threads/<repo>/<16 hex digits>.jsonl for the thread `<repo>/<16 hex digits>` (docs/THREAD-RECORD.md, step 1):
the log records events, and everything else is worked out from them.

A line is written at the moment its event already happens, by the code that sees it, beside the file that holds it
today (marks/, the list's own file, commit-marks.jsonl, pr-marks.jsonl), and names what it concerns by ID. rebuilt
gives a thread's name, list, commits and PR from the log alone.

  {"n": 4, "at": "2026-11-26T10:02:11", "by": "agent:claude", "kind": "commit", "sha": "…", "subject": "…", …}

  n     the line's number in its file, from 1, given while the file is the writer's alone (its lock)
  at    when, local to the second (base.format_local_time), or the time the event's own record carries
  by    who made the event: YOU, "agent:<one of kinds.AGENTS>" (agent), or SHABASH: for one Shabash made (a prompt it
        sent) and for one it saw without seeing who made it (a list as a read found it, a PR found on GitHub, a
        commit's copy after a rebase)
  kind  one of KINDS, each with the IDs it concerns (Event)

A log is made when its thread is (append's new, with the thread's first `named`), or for a thread from before
the log when the app opens (oldthreads.move_old_threads, docs/THREAD-RECORD.md step 6). Every other event of a thread with no log is
left out. A log always starts with a `named` line: while it has no line, only a `named` one is
written. A writer waits for the writers ahead of it (levers.THREAD_LOG_WAIT_SECONDS). A line that can't be
written (the lock held past that wait by a writer stopped or slowed, a full disk) is left out and said in errors.log; only a
list's line is written later, at the next hook's read of the list, with that read's time and
place in the log.

It holds no prompt's words. A prompt's line is where the prompt is, never what it says: its chat and its time, the
address a mark has (marks.prompt_of), so its words are read from the agent's own history, which Shabash already
reads. What it does hold of the person's and the agent's words is what today's files hold already: a task's name
(the marks), each step's words (the list's file) and a commit's subject (the commit stamps).

A list is kept whole each time a hook's read finds it isn't the log's last (`steps`: every step's words, spec id and
tick), and rebuilt gives that last list. The app's reads of a list write nothing: a list changes through an agent's
tool call, which its hook reads. Nothing in the log says which step of one list is which step of the list before:
that isn't known until the agent says so (the typed calls, docs/THREAD-RECORD.md step 3). When a step with a spec id was
ticked can be read from the first `steps` line of the run that shows it done.

Only a thread whose ID threadid.mint made has a log: its file is named by that ID, never by anything read from a
name. The folder is Shabash's own, beside marks/, where an agent can't write; it's still opened one name at a time
without following a link (own.folder_fd, the walk checklist's files are reached by), and only as a plain file with
one name (own.open_made, own.one_file), so a link, a hard link, a pipe or a folder put at threads/ or below it is
never read or written through.

From step 3 a thread an agent records through Shabash's helper also has the typed kinds (SHAPES): its asks, its
sizing, questions and answers, its plan, the ask started, decisions and each check's result, each naming what it
concerns by an ID Shabash minted (threadrecord.mint, through append_made). From step 5 Shabash's hook adds a plan
reader's start and what it made of the plan (`reading`, `read`: planread), by the plan's line and the IDs it named. A line of one of those kinds is written
only whole: every field its shape names, in its type, and no other. A line of a kind this build doesn't know (a newer
build wrote it) is passed over on read and still counted when the next line is numbered.

Standalone (the standard library, base, kinds, levers, own and threadid), so the hooks and the receipt carry a copy
(plugin/hooks/threadlog.py and plugin/scripts/threadlog.py, made by mac/build.sh) and any module can import it:
the hooks hand it a list they read (listwrite.log_steps), prmarks a PR, rewrites a rebased commit's copy, the hooks the
rest."""

from __future__ import annotations

import os, re

import base  # a lock waited for only so long, a JSON-lines file's records, the time stamp
import kinds  # the closed sets a typed line's words come from
import own  # Shabash's own files, never recorded as a read of the person's
import threadid  # which IDs name a thread's file

TYPE_CHECKING = False  # never true when it runs: the hooks carry this file and load no typing
if TYPE_CHECKING:
    from typing import Callable, Iterable, Mapping, Optional, Sequence, TypedDict

    from typing_extensions import NotRequired, TypeGuard  # typing's own from 3.11 and 3.10

    class Step(TypedDict, total=False):
        """A step of a list, as a `steps` line keeps it."""

        text: str
        id: str  # its spec id (`S3`), when its line ends with one
        done: bool  # ticked

    from records_carried import AskPlan  # an ask's own plan (STEP_PLAN), as the Work tab's step opens to it

    class PlanAsk(AskPlan, total=False):
        """What a plan says of one ask: its own plan, and these."""

        before: str
        after: str
        where: str  # where the person sees it
        not_when: list[str]  # the cases it doesn't cover; none, or left out, for none
        folders: list[str]  # the folders its work is in, as the agent declared them

    class PlanCheck(TypedDict):
        id: str  # C<n>
        ask: str  # R<n>
        text: str
        whose: kinds.CheckWhose
        way: NotRequired[
            kinds.CheckWay
        ]  # an agent's check: how it's run, and what; a check saved before they were asked has neither
        run: NotRequired[str]
        plain: NotRequired[
            bool
        ]  # its words were read for code as it was saved (threadrecord._plain_words); absent on an older line

    class PlanDecision(TypedDict):
        id: str  # D<n>
        picked: str
        why: str

    class TurnedDown(TypedDict):
        way: str
        why: str

    class Risk(TypedDict, total=False):
        id: str  # K<n>
        text: str
        check: str  # the check that covers it, C<n>
        then: str  # what happens to it with this change, one box

    class PlanOutcome(TypedDict):
        when: str  # an answer to the plan's decides, one box
        then: str  # what happens then, one box
        kind: kinds.OutcomeKind  # where it ends: its box's colour

    class Spec(TypedDict, total=False):
        """A task's product spec, as a line gives it and as the record keeps it.

        The record's spec is threadrecord.Spec, folded from its lines. A line has the parts its save gave; the folded spec has every part, "" and [] for one never given."""

        problem: str  # the problem as the person sees it
        success: str  # how they'll know it's solved
        non_goals: list[str]  # what it leaves out on purpose
        start: str  # its picture, each one box: what starts it, what happens now, and once it's done
        before: str
        after: str

    from records_carried import ReviewComment  # a PR's review comment, as a `reviewed` line keeps it

    class Line(TypedDict, total=False):
        """What every line of a log has: the thread log's and the chat log's (chatlog.Event)."""

        n: int
        at: str
        by: str
        kind: str

    class Event(Spec, total=False):
        """One line of a thread's log. n, at, by and kind are on every line; the rest by its kind."""

        n: int
        at: str
        by: str
        kind: str
        sid: Optional[str]  # the chat: named, commit, pr, prompt
        title: str  # named: the task's name
        short: Optional[str]  # named: its short name, when the agent wrote one
        filed: bool  # named: filed for later, not the task the chat is on
        steps: list[Step]  # steps: the whole list, as a read found it
        sha: str  # commit
        subject: Optional[str]  # commit
        branch: Optional[str]  # commit, pr; taken_up: the branch a follow-up was started on, before its chat named it
        repo: Optional[str]  # commit, pr: the project's key
        agent: Optional[str]  # commit, result: the subagent that made it, by Claude Code's ID for it
        claimed: bool  # commit: made before the chat named this task, and taken by it when it did
        copy_of: Optional[str]  # commit: the commit a rebase replaced with this one (rewrites.stamp_copies)
        taken: bool  # commit: stamped again for another thread, so no longer this one's
        number: int  # pr, reviewed: the PR's number
        comments: list[ReviewComment]  # reviewed
        url: Optional[str]  # pr
        how: Optional[str]  # pr: one of prmarks.HOWS
        merged: bool  # pr: the PR an old thread's list was put away with (its `Merged in #` line), at the move
        t: int  # prompt: when it was sent, in ms: with sid, where it is in the chat's history (marks.prompt_of)
        # the typed kinds, each with exactly its fields in SHAPES. sid is also on ask, started and result
        id: str  # ask (R<n>), question (Q<n>), decision (D<n>): minted by threadrecord.mint, or the one it rewords
        text: str  # ask, question, answer, decision
        type: kinds.StepKind  # ask
        work: kinds.ThreadWork  # sized
        ignored: bool  # sized: only files git ignores
        owner: str  # sized
        follows: str  # sized: the thread it carries on
        repos: list[str]  # sized
        company: str  # sized
        route: kinds.TaskRoute  # sized: where its PR goes (listheader.set_route)
        scope: str  # sized: why that route fits
        pick: str  # question: what the agent would pick
        ask: str  # question (optional), started, decision, commit (the ask last started in its chat): R<n>
        q: str  # answer: its question, Q<n>
        asks: dict[str, PlanAsk]  # plan: by ask
        checks: list[PlanCheck]  # plan
        approach: str  # plan
        decisions: list[PlanDecision]  # plan
        turned_down: list[TurnedDown]  # plan
        risks: list[Risk]  # plan
        decides: str  # plan: How it works, the one question it answers each time it runs
        outcomes: list[PlanOutcome]  # plan: each answer to decides, and where it ends
        no_risks: str  # plan: why it has none
        cost: str  # plan
        reuses: list[str]  # plan
        standards: list[str]  # plan
        docs: list[str]  # plan: the sections of the repo's own docs the agent read
        cause: str  # plan: a fix's
        why: str  # decision
        check: str  # decision, result: C<n>
        question: str  # decision: Q<n>
        commit: str  # decision: the commit it's about, by its ID, always with the ask it counts for
        pr: int  # decision: one of the thread's own PRs (a `pr` line's number) that did the ask's work, with that ask
        result: kinds.StepResult  # decision: one of kinds.DECISION_RESULTS, when it closes an ask or a check
        passed: bool  # result: left out for an Undo
        dirty: bool  # result: tracked files had uncommitted changes at the run
        files: list[Seen]  # result: a dirty pass's uncommitted tracked files, each by its name's hash (SEEN)
        carried_from: int  # result: Shabash's, saying the pass on that line stands for this commit
        touches: list[str]  # commit: the asks whose folders hold a file it changed
        outside: bool  # commit: it changed a file in no ask's folders
        brought: bool  # commit: a merge, or another commit's work carried here (a cherry-pick, a rebase's copy)
        added: int  # commit: the lines it added (commit_asks: git's numstat), never for a merge
        removed: int  # commit: and removed
        plan: int  # reading, read: the plan read, approved: the plan approved, each by its `plan` line's n
        said_at: str  # approved: when the person last sent a message, as their agent's record has it
        found: kinds.ReadResult  # read: what the reader made of it (planread.said)
        unclear: list[Unclear]  # read: each place it named, by ID, never its words
        line: int  # decision: a moved thread's step taken off that can be no ask, by its place in dropped_lines
        follow_up: int  # taken_up: a moved thread's follow-up, by its place in the `moved` line's
        thread: str  # taken_up: the thread a follow-up was started as
        lines: int  # grown: the branch's changed lines when the hook counted them
        limit: int  # grown: levers.PLAN_LINES then

    class MovedAsk(TypedDict, total=False):
        """A step of an old thread's list, as its `moved` line keeps it (_MOVED_ASK)."""

        id: str  # R<n>
        text: str
        type: kinds.StepKind
        done: bool
        dropped: bool
        own: bool
        result: kinds.StepResult
        now: str
        why: str
        cause: str
        until: str

    class MovedCheck(TypedDict, total=False):
        """A check of an old thread's, as its `moved` line keeps it (_MOVED_CHECK)."""

        id: str  # C<n>
        text: str
        whose: kinds.CheckWhose
        ask: str  # R<n>, only where the old spec's S-id settles it
        result: kinds.TestResult
        problem: str
        by: str
        until: str

    class MovedQuestion(TypedDict):
        id: str  # Q<n>
        text: str  # a `You:` step's words whole: its pick and answer inside them
        done: bool

    class MovedLine(TypedDict):
        text: str  # an In review step's words
        done: bool

    class MovedStart(TypedDict, total=False):
        at: int  # a follow-up started as its own task, by its place in follow_up
        branch: str

    class DocLine(TypedDict, total=False):
        text: str
        done: bool  # a box's tick; left out for a line that isn't a box

    class DocPart(TypedDict, total=False):
        """A spec's or plan's part as a `moved` line keeps it (_DOC_PART)."""

        id: str  # S<n>, P<n>; left out for a note
        title: str
        serves: list[str]
        lines: list[DocLine]

    class MovedDoc(TypedDict, total=False):
        """A `moved` line's doc: the spec and plan as the drawer read them (SHAPES["moved"]'s doc)."""

        spec: list[DocPart]
        plan: list[DocPart]
        notes: list[DocPart]
        design: list[str]
        standards: list[str]
        docs: list[str]
        risks: list[dict[str, str]]
        holds_plan: bool
        plan_due: bool
        in_parts: list[str]

    class Moved(TypedDict, total=False):
        """A `moved` line (SHAPES["moved"]): n, at, by and kind, and the rest as its shape says."""

        n: int
        at: str
        by: str
        kind: str
        list: str
        ident: dict[str, int]
        asks: list[MovedAsk]
        questions: list[MovedQuestion]
        checks: list[MovedCheck]
        review: list[MovedLine]
        follow_up: list[str]
        started: list[MovedStart]
        handoff: str
        proof: str
        task: str
        doc: MovedDoc
        plan_open: list[dict[str, str]]
        other_lines: list[str]
        order: list[str]  # the old list's steps by their IDs, in its order
        dropped_lines: list[str]  # the old list's steps taken off and not agreed that can be no ask, words whole

    class Unclear(TypedDict, total=False):
        """A place a plan's reader named (a `read` line's unclear): an ask (R<n>) or a part, and why."""

        ask: str  # R<n>: the ask whose spec step it named
        part: kinds.PlanPart  # or the part of the spec or plan it named
        why: kinds.ReadWhy

    class Seen(TypedDict, total=False):
        """A file as a dirty pass saw it (SEEN)."""

        id: str
        size: int
        ctime_ns: int  # the file's ctime

    class Commit(TypedDict):
        sha: str
        subject: str

    class Rebuilt(TypedDict):
        """A thread as its log alone gives it (rebuilt)."""

        title: Optional[str]
        short: Optional[str]
        steps: list[Step]
        commits: list[Commit]
        pr: Optional[int]


FOLDER = "threads"
YOU, SHABASH = "you", "shabash"
LETTERS = "RQCDK"  # the IDs minted in a log: an ask's, a question's, a check's, a decision's and a risk's
STRS, HEX, SID, ASKED = "strs", "hex", "sid", "asked"
YOURS, DAY, THREAD = "yours", "day", "thread"  # a `You:` step's words (yours); a day, YYYY-MM-DD; a minted thread ID
# Each typed kind's fields besides n, at, by and kind, a `?` after one that may be left out, each with what fits it:
# str, bool or int (a whole number of 0 or more), a tuple (one of its words), a letter of LETTERS (an ID of that
# letter; `Rs`: a list of them), STRS (a list of words), HEX (a commit's ID, _hex), SID (a chat's, _sid), ASKED (an
# ask's words: never a person's step, yours, nor a tried check's line, tried), YOURS, DAY, THREAD, [a shape] (a list
# of records of it), {"R": a shape} (a record of it for each ask's ID) or {any other names: their shapes} (one record
# of that shape). No field that isn't the person's or the agent's own words takes free text
# a file as a dirty pass saw it: its name's hash (check_runs.name_id), and its size and last-changed time (ctime) in
# ns from lstat, both left out for a file the change deletes
SEEN: dict[str, object] = {"id": HEX, "size?": int, "ctime_ns?": int}
_RISK: dict[str, object] = {"id": "K", "text": str, "check?": "C", "then?": str}
# an ask's own plan in a `plan` line (_PLAN's asks): the product parts it changes, how, in one line, the way picked
# and the one turned down
STEP_PLAN = ("parts", "how", "picked", "turned_down")
_PLAN: dict[str, object] = {
    # each ask's folders, which place its commits (commit_asks); a plan saved before the checklist became the spec also has before, after,
    # where and not_when, read and never used since the checklist became the product spec. Each ask's own plan, which
    # its step opens to on the Work tab (threadview.step_plan): the product parts it changes, how, the way picked and
    # the one turned down, each left out by a plan saved before they were asked
    "asks": {"R": {"folders": STRS, "parts?": STRS, "how?": str, "picked?": str, "turned_down?": str}},
    # an agent's check says how it's run (way) and what (run): a plan from before they were asked has neither
    # plain: its words were read for code as it was saved, on an ask's line too; absent on an older line
    "checks": [
        {
            "id": "C",
            "ask": "R",
            "text": str,
            "whose": kinds.CHECK_WHOSE,
            "way?": kinds.CHECK_WAYS,
            "run?": str,
            "plain?": bool,
        }
    ],
    "decisions?": [{"id": "D", "picked": str, "why": str}],
    "turned_down?": [{"way": str, "why": str}],
    "risks?": [_RISK],
    # How it works: the one thing the change decides, and where each answer ends
    "outcomes?": [{"when": str, "then": str, "kind": kinds.OUTCOME_KINDS}],
    **{k: str for k in ("approach?", "no_risks?", "cost?", "cause?", "decides?")},
    **{k: STRS for k in ("reuses?", "standards?", "docs?")},
}
SHAPES: dict[str, dict[str, object]] = {
    # an agent's ask has its kind and its chat always (_unfit): only one of yours (Add to steps on a moved thread's
    # follow-up) may have neither
    "ask": {"id": "R", "text": ASKED, "type?": kinds.STEP_KINDS, "sid?": SID, "plain?": bool},
    "sized": {
        "work?": kinds.THREAD_WORKS,  # on a thread's first `sized` line always (_write)
        "ignored?": bool,
        "repos?": STRS,
        "owner?": str,
        "follows?": str,
        "company?": str,
        "route?": kinds.TASK_ROUTES,  # where its PR goes, and why, as save_task said: fixed once given
        "scope?": str,
    },
    # the thread's product spec, as save_task gave it: each part given replaces that part (threadrecord.fold)
    "spec": {"problem?": str, "success?": str, "non_goals?": STRS, "start?": str, "before?": str, "after?": str},
    # an agent's question says what it would pick always (_unfit): only Shabash's (a moved thread's chat that ended
    # asking you, srv_job.send_to_open_chat) has its `You:` step's words whole, as a moved question does
    "question": {"id": "Q", "text": str, "pick?": str, "ask?": "R"},
    "answer": {"q": "Q", "text": str},
    "plan": _PLAN,
    "started": {"ask": "R", "sid": SID},
    # the person approved a saved plan, by its `plan` line's n, where the repo has the plan-approval block
    # (thread_calls.save): said_at is when they last sent a message, after that plan was saved; never their words
    "approved": {"plan": int, "said_at": str, "sid": SID},
    "decision": {
        "id": "D",
        "text": str,
        "why": str,
        "ask?": "R",
        "check?": "C",
        "question?": "Q",
        "commit?": HEX,
        # one of the thread's own PRs (a `pr` line's number) that did the ask's work, named with that ask: its commits
        # were made where no hook stamped them for it (a stacked PR's own copy), so the PR stands for them
        "pr?": int,
        # a moved thread's step taken off that can be no ask, by its place in the `moved` line's dropped_lines
        "line?": int,
        "result?": kinds.DECISION_RESULTS,
    },
    "result": {
        "check": "C",
        "passed?": bool,
        "sha?": HEX,
        "dirty?": bool,
        "sid?": SID,
        "agent?": SID,
        "files?": [SEEN],  # a dirty pass's uncommitted tracked files (check_runs.seen)
        "carried_from?": int,  # Shabash's: the pass of this line `n` stands for the commit sha (check_runs.carry)
    },
    # Shabash's hook, never an agent (planread): a plan's reader started, by Claude Code's ID for it, and what it
    # made of the plan when it ended, each place it named by its ID (an ask's, or a part's of kinds.PLAN_PARTS)
    "reading": {"plan": int, "agent": SID, "sid": SID},
    "read": {
        "plan": int,
        "agent": SID,
        "found": kinds.READ_RESULTS,
        "unclear?": [{"ask?": "R", "part?": kinds.PLAN_PARTS, "why": kinds.READ_WHYS}],
    },
    # Shabash's hook, never an agent (before_tool._plan_first): a change's branch passed levers.PLAN_LINES changed
    # lines with no plan saved for its open asks, counted at an edit; from then on its asks need a plan
    "grown": {"lines": int, "limit": int},
    # Shabash's, never an agent (review.log_reviews): a PR's review comments as GitHub last gave them, each by who, on
    # which file and line, its page and the commit it was made on, never its words (trust rule 1)
    "reviewed": {
        "number": int,
        "comments": [
            {"author": str, "path": str, "line?": int, "url": str, "sha": HEX, "resolved?": bool, "outdated?": bool}
        ],
    },
}
# A thread from before the record, read once from its own files and kept as data (docs/THREAD-RECORD.md step 6): its
# steps as asks (each tick, kind, result and Now, Why or Cause line; dropped: taken off and not yet agreed; own:
# Shabash's own step, never the work; until: the day it waits for), its `You:` steps whole, its checks (linked to an
# ask only where the old spec's S-id settles it), In review, Follow-up and the follow-ups started as their own task
# (by their place in follow_up), its Hand-off, Proof and task lines, the spec and plan as the drawer read them, and
# the plan's open boxes. other_lines: the list's lines that are none of these, as written: kept for the thread's
# notes file alone, never the list or the page. By Shabash only (_unfit). A doc's part may have no title: its
# heading said only its ID (`## P1.`)
_DOC_PART: dict[str, object] = {"id?": str, "title?": str, "serves?": STRS, "lines": [{"text": str, "done?": bool}]}
_MOVED_ASK: dict[str, object] = {
    "id": "R",
    "text": ASKED,
    "type?": kinds.STEP_KINDS,
    "done": bool,
    "dropped?": bool,
    "own?": bool,
    "result?": kinds.STEP_RESULTS,
    **{k: str for k in ("now?", "why?", "cause?")},
    "until?": DAY,
}
_MOVED_CHECK: dict[str, object] = {
    "id": "C",
    "text": str,
    "whose": kinds.CHECK_WHOSE,
    "ask?": "R",
    "result?": kinds.TEST_RESULTS,
    "problem?": str,
    "by?": (YOU, *("agent:" + a for a in kinds.AGENTS)),
    "until?": DAY,
}
SHAPES["moved"] = {
    "list": str,
    "ident?": {"size": int, "mtime_ns": int, "ino": int},
    "asks?": [_MOVED_ASK],
    "questions?": [{"id": "Q", "text": YOURS, "done": bool}],
    "checks?": [_MOVED_CHECK],
    "review?": [{"text": str, "done": bool}],
    "follow_up?": STRS,
    "started?": [{"at": int, "branch?": str}],
    **{k: str for k in ("handoff?", "proof?", "task?")},
    "doc?": {
        **{k: [_DOC_PART] for k in ("spec?", "plan?", "notes?")},
        **{k: STRS for k in ("design?", "standards?", "docs?")},
        "risks?": [{"text": str, "expects?": str, "covered?": str}],
        "holds_plan?": bool,
        "plan_due?": bool,  # a doc with no plan yet, which the old list was told to write (threaddocs.doc_open)
        "in_parts?": "Cs",  # the checks whose `Test` line is one of a spec or plan part's lines above
    },
    "plan_open?": [{"part": str, "text": str}],
    "other_lines?": STRS,
    "dropped_lines?": STRS,
    "order?": STRS,  # the old list's steps by their IDs (R<n>, Q<n>) in its order
}
# a moved thread's follow-up (by its place in the `moved` line's follow_up) taken up: into the steps as a new ask, or
# started as a thread of its own, by its ID or, pressed Start before its chat named it, by the branch it starts on, as
# the old list's `[>]` said; exactly one of the three (_unfit)
SHAPES["taken_up"] = {"follow_up": int, "ask?": "R", "thread?": THREAD, "branch?": str}
TAKEN_AS = ("ask", "thread", "branch")
# the fields a kind's line lacks only when its maker is this one; from any other maker it has each (SHAPES' notes)
MAY_LACK: dict[str, tuple[str, tuple[str, ...]]] = {"ask": (YOU, ("type", "sid")), "question": (SHABASH, ("pick",))}
# what a decision may name: one of them at most, but a commit or a PR, each named only with the ask it counts for
DECISION_NAMES = ("ask", "check", "question", "commit", "pr", "line")
COMMIT_MORE: dict[str, object] = {
    "ask?": "R",
    "touches?": "Rs",
    "outside?": bool,
    "brought?": bool,
    "added?": int,
    "removed?": int,
}  # its typed fields
_COMMIT: dict[str, object] = {**COMMIT_MORE, "sha?": HEX, "copy_of?": HEX}  # and, when it's written, its IDs
KINDS = ("named", "steps", "commit", "pr", "prompt", *SHAPES)


def agent(name: str) -> str:
    """An event's `by` for a coding agent, by its name in kinds.AGENTS."""
    return "agent:" + name


def path(home: str, tid: object) -> str | None:
    """Where thread tid's log is in the data folder home; None for an ID threadid.mint didn't make, which names no
    file (an old name-made ID, or a mark the hook couldn't place)."""
    if not threadid.minted(tid):
        return None
    repo, _, name = str(tid).partition("/")
    return os.path.join(home, FOLDER, repo, name + ".jsonl")


def _numbered(d: dict[str, object]) -> TypeGuard[Event]:
    """A line as any build's append writes one: its number, time, maker and kind in their types."""
    return all(isinstance(d.get(k), t) for k, t in (("n", int), ("at", str), ("by", str), ("kind", str)))


def is_line(d: Mapping[str, object], kinds: tuple[str, ...]) -> bool:
    """A line as a log's append writes one, of one of kinds: its number, time, maker and kind in their types. Its
    other fields are the callers' own. The chat log's test (chatlog); the thread log's is _is_event."""
    return all(isinstance(d.get(k), t) for k, t in (("n", int), ("at", str), ("by", str))) and d.get("kind") in kinds


def _is_event(d: dict[str, object]) -> TypeGuard[Event]:
    """A line this build reads: one append writes, of a kind it knows, a typed kind's with every field of its shape
    in its type (so a reader never meets half of one). A line of another kind, or with a field more (a newer
    build's), is let by: the first passed over, the second read. Its other fields are append's callers' own."""
    return _numbered(d) and d.get("kind") in KINDS and not _unfit(d, False)


def number(of: object, letter: str) -> int | None:
    """The number of an ID of that letter (`R3`: 3); None for anything else."""
    if isinstance(of, str) and of[:1] == letter and of[1:].isascii() and of[1:].isdigit():
        return int(of[1:])
    return None


def _hex(v: object) -> bool:
    """A commit's ID as git prints one, short or whole (SHA-1 or SHA-256): 7 to 64 hex digits."""
    return isinstance(v, str) and 7 <= len(v) <= 64 and all(c in "0123456789abcdef" for c in v)


def _sid(v: object) -> bool:
    """A chat's ID as each agent gives one: letters, digits, `-` and `_`, 64 at most. Never words."""
    return isinstance(v, str) and 0 < len(v) <= 64 and v.isascii() and v.replace("-", "").replace("_", "").isalnum()


def yours(text: str) -> bool:
    """Whether a step's words start as a person's step, a question included: spaces, `You`, spaces, a colon, in any
    case. The one rule for it: threadlog.yours reads a list by it, and an ask's words can't start so (ASKED), since
    the list written from the log would then read the agent's ask as the person's to do."""
    said = text.lstrip()
    return said[:3].lower() == "you" and said[3:].lstrip()[:1] == ":"


# a Test line that says how its check went, as checklist_text.TEST_BOX reads one in a ticked box (`Test passed:`, `Test
# (you) failed:`): an ask's words can't start so (ASKED), since its step, ticked, would read as that check
TRIED = re.compile(r"(?i)Test(?:[ \t]*\([^)\n]{1,60}\))?[ \t]+(?:passed|failed):")


def tried(text: str) -> bool:
    """Whether a step's words start as a tried check's line (TRIED)."""
    return bool(TRIED.match(text.lstrip()))


TYPING = ("ask", "moved")  # the kinds that make a thread typed: an ask, or a thread from before the record moved in


def moved(e: Mapping[str, object]) -> TypeGuard[Moved]:
    """Whether a line read from a log (events: whole, in its shape) is a `moved` one."""
    return e.get("kind") == "moved"


def typed(log: Iterable[Event]) -> bool:
    """Whether a thread's log makes it a typed thread: it has an `ask` line, or a `moved` one (an old thread moved
    into the record). From its first, and for good."""
    return any(e["kind"] in TYPING for e in log)


def _fits(v: object, t: object, known: bool) -> bool:
    """Whether a field's value is what its shape says (SHAPES). known: as _off's."""
    if t is str or t is bool:
        return isinstance(v, bool) if t is bool else isinstance(v, str)
    if t is int:
        return isinstance(v, int) and not isinstance(v, bool) and v >= 0
    if isinstance(t, tuple):
        return v in t
    if t == STRS:
        return isinstance(v, list) and all(isinstance(x, str) for x in v)
    if t in (HEX, SID):
        return _hex(v) if t == HEX else _sid(v)
    if t == ASKED:
        return isinstance(v, str) and not yours(v) and not tried(v)
    if t == YOURS:
        return isinstance(v, str) and yours(v)
    if t == DAY:
        return isinstance(v, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", v) is not None
    if t == THREAD:
        return threadid.minted(v)
    if isinstance(t, str):
        return (
            all(number(x, t[0]) is not None for x in v) if isinstance(v, list) and t[1:] else number(v, t) is not None
        )
    if isinstance(t, list):
        return isinstance(v, list) and all(isinstance(x, dict) and not _off(x, t[0], known) for x in v)
    if not isinstance(t, dict) or not isinstance(v, dict):
        return False
    if list(t) != ["R"]:  # one record of that shape
        return not _off(v, t, known)
    return all(number(k, "R") is not None and isinstance(x, dict) and not _off(x, t["R"], known) for k, x in v.items())


def _off(d: Mapping[str, object], shape: Mapping[str, object], known: bool) -> str | None:
    """The first field of a record that isn't its shape's, by its name: one missing, one of another type, or (known:
    a write) one the shape doesn't have. A field with nothing in it counts as left out, as it's written."""
    said = {k: v for k, v in d.items() if v is not None and v != ""}
    for name, t in shape.items():
        k = name.rstrip("?")
        if (k == name and k not in said) or (k in said and not _fits(said[k], t, known)):
            return k
    return next((k for k in sorted(said) if k not in shape and k + "?" not in shape), None) if known else None


def _unfit(event: Mapping[str, object], known: bool) -> str | None:
    """The first field of a line that isn't its kind's shape's (_off): a typed kind's, a commit's typed fields, and
    the second thing a decision names (it's about one ask, check or question at most, and a commit or a PR only with
    its ask), or a commit or PR it names alone. None for a line that is whole, and for the kinds with no shape."""
    kind = event.get("kind")
    if kind == "commit":
        shape = _COMMIT if known else COMMIT_MORE  # a log's own lines are read as they were written
        return _off({k: v for k, v in event.items() if k + "?" in shape}, shape, known)
    if not isinstance(kind, str) or kind not in SHAPES:
        return None
    named = [k for k in DECISION_NAMES if event.get(k)] if kind == "decision" else []
    off = _off({k: v for k, v in event.items() if k not in ("n", "at", "by", "kind")}, SHAPES[kind], known)
    if not off and kind in ("moved", "grown", "reviewed") and event.get("by") != SHABASH:
        return "by"
    if not off and kind == "taken_up" and sum(bool(event.get(k)) for k in TAKEN_AS) != 1:
        return "thread"
    if not off and kind in MAY_LACK and event.get("by") != MAY_LACK[kind][0]:
        off = next((k for k in MAY_LACK[kind][1] if not event.get(k)), None)
    if off or named in ([], ["ask", "commit"], ["ask", "pr"]):
        return off
    return named[1] if len(named) > 1 else named[0] if named[0] in ("commit", "pr") else None


def _open(home: str, p: str, flags: int, make: bool = False) -> int:
    """os.open for the file p below the data folder home, reached without following a link and only as a plain file
    with one name (own.folder_fd, own.open_made, own.one_file: the walk and checks checklist's files are opened by),
    so a link, a hard link, a pipe or a folder at its name is refused. make: its folders made when they aren't there.
    Only the person can read what it makes, whatever the writer's umask. Raises OSError."""
    names = os.path.relpath(p, home).split(os.sep)
    d = own.folder_fd(home, names[:-1], make, 0o700)
    try:
        # never cut short on opening: a hard link's other name is refused below, untouched
        fd = own.open_made(d, names[-1], flags & ~os.O_TRUNC, 0o600)
    finally:
        os.close(d)
    try:
        own.one_file(fd)
    except OSError:
        os.close(fd)
        raise
    return fd


def _lines(home: str, p: str) -> list[Event]:
    try:
        fd = _open(home, p, os.O_RDONLY)
    except FileNotFoundError:  # no event yet
        return []
    try:
        return events(fd)
    finally:
        os.close(fd)


def records(log: int) -> list[dict[str, object]]:
    """Every line of an open log that holds a record, from its first, in the order written, whatever its kind and
    whether or not this build reads it (events): for what must see a newer build's lines too (threadrecord.mint)."""
    with os.fdopen(os.dup(log), errors="ignore") as fh:
        fh.seek(0)  # a log open to append still writes at its end
        return list(base.json_records(fh))


def events(log: int) -> list[Event]:
    """Every event of an open log, from its first line, in the order written: read's, for a writer that holds the
    log (append_made's make). Each a fresh record its reader may change; each line weighed once (_event_line)."""
    with os.fdopen(os.dup(log), errors="ignore") as fh:
        fh.seek(0)  # a log open to append still writes at its end
        got: list[Event] = []
        for line in fh:
            d = base.json_object(line)
            if d is not None and _event_line(d, line):
                got.append(d)
        return got


# whether a log's line is an event (_is_event), by its text's hash: a line is weighed once in a process, however many
# readers read its log. A commit's hook reads its thread's log several times (each module reads it for itself),
# and weighing every file of each dirty pass's line (SEEN) each time would cost tens of ms on a large pass
_WEIGHED: dict[bytes, bool] = {}
_WEIGHED_MAX = 4096  # lines kept: above a long thread's log; the server runs for days


def _event_line(d: dict[str, object], line: str) -> TypeGuard[Event]:
    """_is_event(d) for d, the record read from line: a pure answer of the line's text, so it's kept by the text's
    hash (_WEIGHED), and a line written since, or one changed in place, is another text and weighed afresh."""
    import hashlib

    key = hashlib.blake2b(line.encode("utf-8", "surrogatepass"), digest_size=16).digest()
    known = _WEIGHED.get(key)
    if known is None:
        known = _is_event(d)
        if len(_WEIGHED) >= _WEIGHED_MAX:
            _WEIGHED.clear()
        _WEIGHED[key] = known
    return known


TAIL = 16384  # bytes of a log's end read first for its last line: longer than any line but a long list's


def _last(fd: int, kind: str | None = None) -> tuple[Event | None, bool]:
    """(the log's last line, or its last of one kind, None for a log with none; whether the log ends where a line
    does), read from its end, so the cost stays the same as the log grows: it runs on every prompt, and parsing
    the whole log for its last number grows with the log. The lines of its end are tried from the last, stopping
    at the first that is such an event: one that isn't (cut off by a full disk) is passed over for the one before it,
    the window doubling until one is found or the whole file is read."""
    size, window = os.fstat(fd).st_size, TAIL
    while True:
        start = max(0, size - window)
        tail = os.pread(fd, size - start, start)
        lines = tail.decode("utf-8", "ignore").splitlines()
        # the window's first line is whole only when the window starts where the file does
        # any build's line: one of a kind this build doesn't know still holds its number, so the next line's is new
        events = (d for d in base.json_records(reversed(lines[1:] if start else lines)) if _numbered(d))
        last = next((d for d in events if kind is None or d["kind"] == kind), None)
        if last or not start:
            return last, not tail or tail.endswith(b"\n")
        window *= 2


def records_at(home: str, p: str) -> list[dict[str, object]]:
    """Every record of the log at p below the data folder home (records), read as a thread's log is (_open); [] for
    a log not made yet. The chat log's read (chatlog.read). Raises OSError as read does."""
    try:
        fd = _open(home, p, os.O_RDONLY)
    except FileNotFoundError:
        return []
    try:
        return records(fd)
    finally:
        os.close(fd)


def read(home: str, tid: object) -> list[Event]:
    """Thread tid's events, in the order written; [] for a thread with none. Raises OSError for a log that can't be
    read (a link where the file or one of its folders should be)."""
    p = path(home, tid)
    return _lines(home, p) if p else []


def wrong_field(event: Mapping[str, object], kinds: tuple[str, ...]) -> str | None:
    """Which field stops a line of any log being written, by its name only: no kind of kinds, no maker, or a number,
    which is the log's to give. None for one that can be. The chat log's first check (chatlog); the thread log's
    is _wrong, which adds its kinds' shapes."""
    if event.get("kind") not in kinds:
        return "kind"
    if not event.get("by") or "n" in event:
        return "n" if event.get("by") else "by"
    return None


def _wrong(event: Mapping[str, object]) -> str | None:
    """Which field stops an event being written, by its name only (an event can hold a commit's subject): no kind of
    KINDS, no maker, a number, which is the log's to give, a chat's ID that isn't one (_sid) or a commit's that isn't
    one (_hex), so neither holds words, or a field that isn't its kind's shape's (_unfit). None for one that can be
    written."""
    first = wrong_field(event, KINDS)
    if first:
        return first
    if event.get("sid") and not _sid(event.get("sid")):
        return "sid"
    return _unfit(event, True)


def append(home: str, tid: object, event: Event, new: bool = False) -> int | None:
    """One event (its by, kind and IDs; its at when its own record carries one) as the next line of thread tid's log,
    numbered and timed, a field with nothing in it (None, "") left out. new: the thread is being made, so its log is
    too; any other event of a thread with no log is left out. -> the line's number, or None when nothing is written
    (no log, or an ID that names none: path). Raises OSError when it can't be written (TimeoutError when its lock
    stays held past levers.THREAD_LOG_WAIT_SECONDS, a second: a hook waits on a stopped writer only so long), and ValueError naming the field of an event that can't be one (_wrong)."""
    _checked(event)
    return _write(home, tid, new, lambda _log: event)


def _checked(event: Mapping[str, object]) -> Mapping[str, object]:
    wrong = _wrong(event)
    if wrong:
        raise ValueError(f"not a thread event: its `{wrong}`")
    return event


def append_made(home: str, tid: object, make: Callable[[int], Mapping[str, object] | None]) -> int | None:
    """append, for an event made from the log it joins: make is asked for it with the open log, once the log is this
    writer's alone and until its line is written (an ID minted from the log's lines, threadrecord.mint: so two
    writers never mint one), or None for no line. The event is of any type: it's written only when it is one
    (_wrong), so a caller's words are checked here and nowhere trusted. Never makes a log. Raises as append does, before anything is
    written."""

    def line(log: int) -> Mapping[str, object] | None:
        event = make(log)
        return None if event is None else _checked(event)

    return _write(home, tid, False, line)


def append_all(
    home: str,
    tid: object,
    make: Callable[[int], Sequence[Mapping[str, object]]],
    new: bool = False,
    then: Callable[[], None] | None = None,
) -> list[int] | None:
    """append_made, for several lines that are one save (a save_task's name, sizing, asks and questions): make gives
    them all from the open log, every one is checked before any is written, and they're written in one write under
    one hold of the lock, so the log gets all of them or none and IDs minted across them are theirs alone. new: a
    save that starts with the thread's `named` line, which makes its log when it has none. then: what the save also
    keeps elsewhere (the chat's mark), done once the lines are written and while the log is still this writer's: when
    it raises, the lines are taken back out, so the save is all of it or none. -> their numbers, or None when nothing
    is written. Raises as append does, or what then raised, with the log as it was: none, when it had none."""
    return _write_all(home, tid, new, lambda log: [_checked(e) for e in make(log)], then)


def _write(home: str, tid: object, new: bool, line: Callable[[int], Mapping[str, object] | None]) -> int | None:
    """append's write of one line. line: asked of the open log once it's this writer's alone, for the event to write,
    or None for none."""

    def lines(log: int) -> list[Mapping[str, object]]:
        event = line(log)
        return [] if event is None else [event]

    wrote = _write_all(home, tid, new, lines)
    return wrote[0] if wrote else None


def _write_all(
    home: str,
    tid: object,
    new: bool,
    lines: Callable[[int], Sequence[Mapping[str, object]]],
    then: Callable[[], None] | None = None,
) -> list[int] | None:
    """Every append's write. lines: asked of the open log once it's this writer's alone, for the events to write, in
    order; none for no line. A log with no line yet takes only a `named` one first, so a log always starts with its
    thread's name: where the first `named` was left out (its lock held, a full disk, a save refused), the file new
    made is taken away again (_drop_empty), else it is there and empty, and every other event is left out until a
    `named` starts it."""
    p = path(home, tid)
    return None if p is None else write_at(home, p, new, lines, then, starts="named")


def _append_held(
    log: int,
    p: str,
    lines: Callable[[int], Sequence[Mapping[str, object]]],
    then: Callable[[], None] | None,
    starts: str | None,
) -> list[int] | None:
    """Append lines' events to the open log while this writer holds its lock, and return their numbers.

    None for no line, or for a log with no line yet whose first event isn't of the kind starts names. A line cut short
    is taken off again, so the call fails as a missed line does; so is every line when then raises.
    """
    import errno, json

    made = lines(log)
    size = os.fstat(log).st_size
    if not made or (starts and made[0].get("kind") != starts and not size):
        return None
    # a thread's first sizing says its work, but an old thread's moved in with it, whose kind no file of
    # its said (a `moved` line, in this write or before it): a fix or a change once its agent says so, or once
    # it grows past the plan size, a change (before_tool._sized_change)
    sized = [i for i, e in enumerate(made) if e.get("kind") == "sized"]
    unsaid = sized and not made[sized[0]].get("work") and not any(e.get("kind") == "moved" for e in made)
    if unsaid and not any(e["kind"] in ("sized", "moved") for e in events(log)):
        raise ValueError("not a thread event: its `work`")
    last, whole = _last(log)
    first, at = (last["n"] if last else 0) + 1, base.format_local_time()
    text = ""
    for n, event in enumerate(made, first):
        said = {k: v for k, v in event.items() if v is not None and v != ""}
        text += json.dumps({"n": n, "at": at, **said}) + "\n"
    # a last write cut off mid-line (a full disk) ends here, so this line isn't joined to it
    data = (text if whole else "\n" + text).encode()
    if os.write(log, data) != len(data):
        # part of a line is no line: what landed is taken off again while the log is still this writer's,
        # so the call fails as a missed line does and its number, and any ID minted for it, were never
        # given. Where that fails too, the next writer starts a line of its own after the part (above)
        os.ftruncate(log, size)
        raise OSError(errno.EIO, f"the thread log's line was cut short: {p}")
    if then is not None:
        try:
            then()
        except BaseException:
            os.ftruncate(log, size)  # the save's lines taken back out, as a line cut short is
            raise
    return list(range(first, first + len(made)))


def write_at(
    home: str,
    p: str,
    new: bool,
    lines: Callable[[int], Sequence[Mapping[str, object]]],
    then: Callable[[], None] | None = None,
    starts: str | None = None,
) -> list[int] | None:
    """Write lines' events to the log at p below the data folder home, under its lock, and return their numbers.

    It is the thread log's write (_write_all) and the chat log's (chatlog.append). starts is the kind a log with no
    line yet must start with (a thread's `named`), or None for any. Raises as append does.
    """
    import errno, fcntl, levers

    try:
        log = _open(home, p, os.O_RDWR | os.O_APPEND | (os.O_CREAT if new else 0), make=new)
    except FileNotFoundError:
        return None  # a thread from before the log: it has none
    try:
        lock = _open(home, p + ".lock", os.O_RDWR | os.O_CREAT)
        try:
            if not base.lock_within(lock, levers.THREAD_LOG_WAIT_SECONDS):
                raise TimeoutError(f"the thread log's lock stayed held: {p}")
            if not os.fstat(log).st_nlink:  # an empty log another writer made and took away while this one waited
                raise FileNotFoundError(errno.ENOENT, "the thread's log was taken away", p)
            try:
                return _append_held(log, p, lines, then, starts)
            finally:
                if new:
                    _drop_empty(home, p, log)
                fcntl.flock(lock, fcntl.LOCK_UN)
        finally:
            os.close(lock)
    finally:
        os.close(log)


def _drop_empty(home: str, p: str, log: int) -> None:
    """A log this write may have made, taken away again while it's still this writer's when it holds no line (the
    save was refused or not written), so a thread whose first save failed has no log, as before it. Only the file
    open as log, by its identity; one that can't be taken away stays, empty, which every reader reads as no log."""
    if os.fstat(log).st_size:
        return
    names = os.path.relpath(p, home).split(os.sep)
    try:
        d = own.folder_fd(home, names[:-1])
        try:
            if own.stat(names[-1], dir_fd=d, follow_symlinks=False).st_ino == os.fstat(log).st_ino:
                os.unlink(names[-1], dir_fd=d)
        finally:
            os.close(d)
    except OSError:
        base.log_failure(f"threadlog: an empty log left {p}")


ASK_LINE = b'"kind": "ask"'  # an `ask` line as _write_all writes one (json.dumps): only a line's own key reads so
MOVED_LINE = b'"kind": "moved"'  # and a `moved` one


def _has_ask(log: int) -> bool:
    """typed, for an open log, parsing nothing: whether its bytes hold an `ask` or a `moved` line's kind. A text an
    agent or a person gave can't hold those bytes: inside a JSON text each `"` is written `\\"`. Cost: one read of the
    file, 1 ms at 2,000 long lines, where parsing them took 40 (tests/test_speed_budgets.py)."""
    said = os.pread(log, os.fstat(log).st_size, 0)
    return ASK_LINE in said or MOVED_LINE in said


DIRTY_LINE = b'"dirty": true'  # a result's dirty field as _write_all writes it (json.dumps)


def holds(home: str, tid: object, line: bytes) -> bool:
    """Whether thread tid's log holds a field as _write_all writes one (ASK_LINE, DIRTY_LINE), parsing nothing, as
    _has_ask: inside a JSON text each `"` is written `\\"`, so no text holds those bytes. False for a thread with no
    log. Raises OSError for one that can't be read."""
    p = path(home, tid)
    if p is None:
        return False
    try:
        fd = _open(home, p, os.O_RDONLY)
    except FileNotFoundError:
        return False
    try:
        return line in os.pread(fd, os.fstat(fd).st_size, 0)
    finally:
        os.close(fd)


def _has(log: int, steps: list[Step]) -> bool:
    """Whether the log's last `steps` line is this list."""
    last = _last(log, "steps")[0]
    return last is not None and last.get("steps") == steps


def keep_list(
    home: str, tid: object, steps: list[Step], again: Callable[[], list[Step] | None] | None = None
) -> int | None:
    """The thread's list as a hook's read just found it, kept as a `steps` line when it isn't the log's last one: so
    a step added, reworded, moved, taken off, ticked or unticked each leaves the whole list, a read that finds
    nothing new leaves nothing, and a line left out once (the lock held, a full disk) is written by the next read. A typed thread's list is never
    kept: Shabash writes it from the log (threadfiles). By
    Shabash: a read saw the list, never who changed it. The list is held against the log's own last `steps` line,
    read from the log's end. When it differs, the list is read from its file once more (again; None: no list to
    keep) once the log is this writer's alone, and that is what's written: so two readers at once write it once, and
    a reader holding an older read never writes it over a newer line. Never raises: what stops it is said in
    errors.log. -> the line's number, or None when nothing is written."""
    p = path(home, tid)
    if p is None:
        return None

    def line(log: int) -> Event | None:
        if _has_ask(log):
            return None  # became typed since the look below
        now = steps if _has(log, steps) or again is None else again()
        return None if now is None or _has(log, now) else {"by": SHABASH, "kind": "steps", "steps": now}

    try:
        fd = _open(home, p, os.O_RDONLY)
    except FileNotFoundError:
        return None  # no log: a thread from before it
    except OSError:
        base.log_failure(f"threadlog.keep_list {p}")
        return None
    try:
        # most reads find the log has it: one open and one read of its end, no lock. A typed thread's log is the
        # source of its list, so the file, a copy, is never kept back: told by one search of the log's bytes
        had = _has(fd, steps) or _has_ask(fd)
    finally:
        os.close(fd)
    try:
        return None if had else _write(home, tid, False, line)
    except OSError:
        base.log_failure(f"threadlog.keep_list {p}")
        return None


def note(home: str, tid: object, event: Event, new: bool = False) -> int | None:
    """append, for a writer that goes on whatever happens to the log: a hook, a read of a list. A log that can't be
    written (a full disk, a link in its place, a lock held past the wait) or an event that can't be one is said in
    errors.log, None is given, and the event is still in the file that holds it today."""
    try:
        return append(home, tid, event, new)
    except (OSError, ValueError):
        base.log_failure(f"threadlog.note {path(home, tid)}")  # by the log's file: which thread's line is missing
        return None


def rebuilt(home: str, tid: object) -> Rebuilt:
    """Thread tid from its log alone: the name and short name last given; its list as the last `steps` line has it
    (each step's words, spec id and tick); its commits each once in the order stamped (under the subject stamped
    last, a commit a rebase replaced listed by its newest copy, in its place, one stamped again for another thread
    left out); and the PR stamped last."""
    out: Rebuilt = {"title": None, "short": None, "steps": [], "commits": [], "pr": None}
    commits: dict[str, Commit] = {}  # by the sha first stamped, in that order
    original: dict[str, str] = {}  # each copy's first original
    taken: set[str] = set()
    for e in read(home, tid):
        kind = e["kind"]
        if kind == "named":
            out["title"], out["short"] = e.get("title"), e.get("short") or out["short"]
        elif kind == "steps":
            out["steps"] = e.get("steps") or []
        elif kind == "commit" and e.get("sha"):
            _commit(e, commits, original, taken)
        elif kind == "pr":
            out["pr"] = e.get("number")
    out["commits"] = [c for first, c in commits.items() if first not in taken]
    return out


def commit_of(e: Event, original: dict[str, str], taken: set[str]) -> tuple[str, bool]:
    """Which of a thread's commits a `commit` line is about, by what a commit's stamp means: -> (the sha that commit
    was first stamped under in this log, whether this line brings back one that had left). The one rule for a
    thread's commits, rebuilt's and threadrecord.fold's. Kept across a log's lines: original, each copy's first
    original, and taken, the commits that left.

    A line stamps its sha for this thread. With copy_of, a rebase replaced that commit with this one: the same commit
    under a new ID, whether or not the log has the original's own line (a line left out, or a stamp from before the
    log), so a copy of one never stamped here is this thread's commit, under the copy's ID. With taken, the commit
    was stamped again for another thread and left this one, under whichever of its IDs the line names. Any later
    line for it that isn't taken (a stamp again, a copy: rewrites stamps a copy only for the thread whose stamp is
    in force) says it is this thread's again."""
    sha, of = e["sha"], e.get("copy_of")
    first = original.get(of or sha, of or sha)
    if e.get("taken"):
        taken.add(first)
        return first, False
    if of:
        original[sha] = first
    back = first in taken
    taken.discard(first)
    return first, back


def _commit(e: Event, commits: dict[str, Commit], original: dict[str, str], taken: set[str]) -> None:
    """A `commit` line taken into rebuilt's commits (commit_of): a new one at the end, one stamped again in its place
    under its new subject, a rebase's copy (copy_of) in its first original's place, under the copy's sha and the
    original's subject (its own, where the log never had the original), and one stamped again for another thread
    (taken) kept in its place but out of the lists, until it's stamped for this one again."""
    first, _ = commit_of(e, original, taken)
    if e.get("taken"):
        return
    subject = commits[first]["subject"] if e.get("copy_of") and first in commits else e.get("subject") or ""
    commits[first] = {"sha": e["sha"], "subject": subject}
