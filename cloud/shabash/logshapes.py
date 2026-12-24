"""What a line of a task's log is: each kind's fields and their types, and the checks a line must pass.

A task's log (threadlog: where it is, and its safe reads and writes) holds one event a line, in the order they
happened:

  {"n": 4, "at": "2026-11-26T10:02:11", "by": "agent:claude", "kind": "commit", "sha": "…", "subject": "…", …}

  n     the line's number in its file, from 1, given while the file is the writer's alone (its lock)
  at    when, local to the second (base.format_local_time), or the time the event's own record carries
  by    who made the event: YOU, "agent:<one of kinds.AGENTS>" (name_agent), or SHABASH: for one Shabash made (a prompt
        it sent) and for one it saw without seeing who made it (a list as a read found it, a PR found on GitHub, a
        commit's copy after a rebase)
  kind  one of KINDS, each with the IDs it concerns (Event)

It holds no prompt's words. A prompt's line is where the prompt is, never what it says: its chat and its time, the
address a mark has (marks.prompt_of), so its words are read from the agent's own history, which Shabash already
reads. What it does hold of the person's and the agent's words is what today's files hold already: a task's name
(the marks), each step's words (the list's file) and a commit's subject (the commit stamps).

From step 3 a thread an agent records through Shabash's helper also has the typed kinds (SHAPES): its asks, its
sizing, questions and answers, its plan, the ask started, decisions and each check's result, each naming what it
concerns by an ID Shabash minted (threadrecord.mint_ids, through threadlog.append_made). From step 5 Shabash's hook adds a plan
reader's start and what it made of the plan (`reading`, `read`: planread), by the plan's line and the IDs it named. A line of one of those kinds is written
only whole: every field its shape names, in its type, and no other (check_event). A line of a kind this build doesn't know (a newer
build wrote it) is passed over on read (is_event) and still counted when the next line is numbered (is_numbered).

Standalone (the standard library, ghrepo, kinds and threadid), so the hooks and the receipt carry a copy beside
threadlog's (plugin/hooks/logshapes.py and plugin/scripts/logshapes.py, made by mac/build.sh).
"""

from __future__ import annotations

import re

import ghrepo  # which owner/name are one repo
import kinds  # the closed sets a typed line's words come from
import threadid  # which IDs name a thread's file

# a PR's page on GitHub or a GitHub server: its owner/name, then its number (a `pr` line's url, a decision's)
PR_ADDRESS = re.compile(r"https?://(?:www\.)?[^/]+/([^/]+/[^/]+)/pull/(\d+)/?$")


def same_pr(said: object, url: object, names: Mapping[str, str]) -> bool:
    """Whether two addresses are one PR's page.

    The same owner/name, in any case or as it was before a rename (names: ghrepo.names_now), and the same number, as
    PR_ADDRESS reads them."""
    a, b = (PR_ADDRESS.match(x.strip()) if isinstance(x, str) else None for x in (said, url))
    return bool(a and b and int(a.group(2)) == int(b.group(2)) and ghrepo.is_one_repo(a.group(1), b.group(1), names))


TYPE_CHECKING = False  # never true when it runs: the hooks carry this file and load no typing
if TYPE_CHECKING:
    from typing import Iterable, Mapping, Optional, TypedDict

    from typing_extensions import NotRequired, TypeGuard  # typing's own from 3.11 and 3.10

    class Step(TypedDict, total=False):
        """A step of a checklist, as a line of the log keeps it.

        The line is a `steps` one.
        """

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
        ]  # its words were read for code as it was saved (callwords.refuse_code_words); absent on an older line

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

        The record's spec is records_task.Spec, folded from its lines. A line has the parts its save gave; the folded spec has every part, "" and [] for one never given."""

        problem: str  # the problem as the person sees it
        success: str  # how they'll know it's solved
        non_goals: list[str]  # what it leaves out on purpose
        before: str  # its picture, each one line: what the person sees now, and once it's done
        after: str

    from records_carried import ReviewComment  # a PR's review comment, as a `reviewed` line keeps it

    class Line(TypedDict, total=False):
        """What every line of a log has, in a task's log and a session's issue log alike.

        The second is the chat log's (chatlog.Event).
        """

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
        id: str  # ask (R<n>), question (Q<n>), decision (D<n>): minted by threadrecord.mint_ids, or the one it rewords
        text: str  # ask, question, answer, decision
        type: kinds.StepKind  # ask
        work: kinds.ThreadWork  # sized
        ignored: bool  # sized: only files git ignores
        owner: str  # sized
        follows: str  # sized: the thread it carries on
        hands_off: str | bool  # sized: the person's own words asking for it, False once taken back
        repos: list[str]  # sized
        company: str  # sized
        route: kinds.TaskRoute  # sized: where its PR goes (listheader.set_route)
        scope: str  # sized: why that route fits
        pick: str  # question: what the agent would pick
        button: str  # question (optional): the word its button says, which asks the agent to go on with the pick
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
        result: kinds.DecisionResult  # decision: when it closes an ask or a check, or says an ask isn't finished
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
        words: str  # approved: how that message starts (said_record.SAID), so the plan shows what was taken as the yes
        found: kinds.ReadResult  # read: what the reader made of it (planread.said)
        unclear: list[Unclear]  # read: each place it named, by ID, never its words
        line: int  # decision: a moved thread's step taken off that can be no ask, by its place in dropped_lines
        follow_up: int  # taken_up: a moved thread's follow-up, by its place in the `moved` line's
        thread: str  # taken_up: the thread a follow-up was started as
        lines: int  # grown: the branch's changed lines when the hook counted them
        limit: int  # grown: levers.PLAN_LINES then

    class MovedAsk(TypedDict, total=False):
        """A step of an old task's checklist, as the line that moved the task into the record keeps it.

        That's its `moved` line (_MOVED_ASK).
        """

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
        """A check of an old task's, as the line that moved the task into the record keeps it.

        That's its `moved` line (_MOVED_CHECK).
        """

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
        """One part of a spec or plan, as the line that moved an old task into the record keeps it.

        That's its `moved` line (_DOC_PART).
        """

        id: str  # S<n>, P<n>; left out for a note
        title: str
        serves: list[str]
        lines: list[DocLine]

    class MovedDoc(TypedDict, total=False):
        """An old task's spec and plan as the drawer read them, kept when the task moved into the record.

        It's a `moved` line's doc (SHAPES["moved"]'s doc).
        """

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
        """The line that moves an old task into the record, with its steps, questions, checks and plan.

        It's a `moved` line (SHAPES["moved"]): n, at, by and kind, and the rest as its shape says.
        """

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
        """A place in a plan that its reader found unclear, and why.

        It's one of a `read` line's unclear: an ask (R<n>) or a part.
        """

        ask: str  # R<n>: the ask whose spec step it named
        part: kinds.PlanPart  # or the part of the spec or plan it named
        why: kinds.ReadWhy

    class Seen(TypedDict, total=False):
        """A file as it was when a check passed on uncommitted changes.

        SEEN is its shape.
        """

        id: str
        size: int
        ctime_ns: int  # the file's ctime


YOU, SHABASH = "you", "shabash"
LETTERS = "RQCDK"  # the IDs minted in a log: an ask's, a question's, a check's, a decision's and a risk's
STRS, HEX, SID, ASKED = "strs", "hex", "sid", "asked"
TYPED_OR_OFF = "typed or off"  # words the person typed, or false once they are taken back
# a `You:` step's words (is_persons_step); a day, YYYY-MM-DD; a minted thread ID
YOURS, DAY, THREAD = (
    "yours",
    "day",
    "thread",
)
# Each typed kind's fields besides n, at, by and kind, a `?` after one that may be left out, each with what fits it:
# str, bool or int (a whole number of 0 or more), a tuple (one of its words), a letter of LETTERS (an ID of that
# letter; `Rs`: a list of them), STRS (a list of words), HEX (a commit's ID, _hex), SID (a chat's, _sid), ASKED (an
# ask's words: never a person's step, is_persons_step, nor a tried check's line, is_tried_step), YOURS, DAY, THREAD,
# TYPED_OR_OFF, [a shape] (a list of records of it), {"R": a shape} (a record of it for each ask's ID) or {any other
# names: their shapes} (one record of that shape). No field that isn't the person's or the agent's own words takes free text
# a file as a dirty pass saw it: its name's hash (check_runs.name_id), and its size and last-changed time (ctime) in
# ns from lstat, both left out for a file the change deletes
SEEN: dict[str, object] = {"id": HEX, "size?": int, "ctime_ns?": int}
_RISK: dict[str, object] = {"id": "K", "text": str, "check?": "C", "then?": str}
# an ask's own plan in a `plan` line (_PLAN's asks): the product parts it changes, how, in one line, the way picked
# and the one turned down
STEP_PLAN = ("parts", "how", "picked", "turned_down")
# what each ask of a plan changes and how it's tested: the files it changes, the functions or names it
# touches, and the tests that check it, each a list of the code's own words. save_plan asks for them on every new
# plan; a plan saved before they were asked has none, and is read as it was
STEP_CODE = ("files", "names", "tests")
_PLAN: dict[str, object] = {
    # each ask's folders, which place its commits (commit_asks); a plan saved before the checklist became the spec also has before, after,
    # where and not_when, read and never used since the checklist became the product spec. Each ask's own plan, which
    # its step opens to on the Work tab (threadview.step_plan): the product parts it changes, how, the way picked and
    # the one turned down, each left out by a plan saved before they were asked; and what it changes and how it's
    # tested (STEP_CODE), written under Steps in its plan file, left out by a plan saved before those were asked
    "asks": {
        "R": {
            "folders": STRS,
            **{f"{k}?": STRS for k in STEP_CODE},
            "parts?": STRS,
            "how?": str,
            "picked?": str,
            "turned_down?": str,
        }
    },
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
        "hands_off?": TYPED_OR_OFF,
        "repos?": STRS,
        "owner?": str,
        "follows?": str,
        "company?": str,
        "route?": kinds.TASK_ROUTES,  # where its PR goes, and why, as save_task said: fixed once given
        "scope?": str,
    },
    # the thread's product spec, as save_task gave it: each part given replaces that part (threadrecord.fold_events)
    "spec": {"problem?": str, "success?": str, "non_goals?": STRS, "start?": str, "before?": str, "after?": str},
    # an agent's question says what it would pick always (_unfit): only Shabash's (a moved thread's chat that ended
    # asking you, srv_job.send_to_open_chat) has its `You:` step's words whole, as a moved question does
    "question": {"id": "Q", "text": str, "pick?": str, "button?": str, "ask?": "R"},
    "answer": {"q": "Q", "text": str},
    "plan": _PLAN,
    "started": {"ask": "R", "sid": SID},
    # the person approved a saved plan, by its `plan` line's n, where the repo has the plan-approval block
    # (thread_calls.save): said_at is when they last sent a message, after that plan was saved, and words how it
    # starts, shown with the plan (threadfiles._plan); a line from before words were kept has none
    "approved": {"plan": int, "said_at": str, "words?": str, "sid": SID},
    "decision": {
        "id": "D",
        "text": str,
        "why": str,
        "ask?": "R",
        "check?": "C",
        "question?": "Q",
        "commit?": HEX,
        # one of the thread's own PRs (a `pr` line's number) that did the ask's work, named with that ask: its commits
        # were made where no hook stamped them for it (a stacked PR's own copy, another repo), so the PR stands for them
        "pr?": int,
        "url?": str,  # that PR's address, when the agent named it by its address (a PR in another repo)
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
        "files?": [SEEN],  # a dirty pass's uncommitted tracked files (check_runs.look_up_files)
        "carried_from?": int,  # Shabash's: the pass of this line `n` stands for the commit sha (check_runs.carry_passes)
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


def name_agent(name: str) -> str:
    """Return the name an agent goes by as the maker of an event.

    It's the event's `by`, from the agent's name in kinds.AGENTS.
    """
    return "agent:" + name


def is_numbered(d: dict[str, object]) -> TypeGuard[Event]:
    """A line as any build writes one: its number, time, maker and kind in their types."""
    return all(isinstance(d.get(k), t) for k, t in (("n", int), ("at", str), ("by", str), ("kind", str)))


def is_line(d: Mapping[str, object], kinds: tuple[str, ...]) -> bool:
    """Whether a record is a whole line of a log, of one of the kinds given.

    It is when its number, time, maker and kind are in their types, as a log's append_event writes one.

    Its other fields are the callers' own. The chat log's test (chatlog); the thread log's is is_event.
    """
    return all(isinstance(d.get(k), t) for k, t in (("n", int), ("at", str), ("by", str))) and d.get("kind") in kinds


def is_event(d: dict[str, object]) -> TypeGuard[Event]:
    """Whether a line of a task's log is one this build reads.

    It's one of a kind it knows, a typed kind's with every field of its shape in its type (so a reader never meets
    half of one). A line of another kind is passed over; one with a field more (a newer build's) is read. Its other
    fields are append_event's callers' own.
    """
    return is_numbered(d) and d.get("kind") in KINDS and not _unfit(d, False)


def parse_number(of: object, letter: str) -> int | None:
    """Return the number in an ID that starts with the letter given, or None for anything else.

    `R3` gives 3.
    """
    if isinstance(of, str) and of[:1] == letter and of[1:].isascii() and of[1:].isdigit():
        return int(of[1:])
    return None


def _hex(v: object) -> bool:
    """Whether a value is a commit's ID as git prints one, short or whole.

    That's SHA-1 or SHA-256: 7 to 64 hex digits.
    """
    return isinstance(v, str) and 7 <= len(v) <= 64 and all(c in "0123456789abcdef" for c in v)


def _sid(v: object) -> bool:
    """Whether a value is a session's ID as an agent gives one, never words.

    It's letters, digits, `-` and `_`, 64 at most.
    """
    return isinstance(v, str) and 0 < len(v) <= 64 and v.isascii() and v.replace("-", "").replace("_", "").isalnum()


def is_persons_step(text: str) -> bool:
    """Whether a step's words mark it as the person's to do, a question included.

    They start with spaces, `You`, spaces, a colon, in any case. The one rule for it: listprogress reads a list by it,
    and an ask's words can't start so (ASKED), since the list written from the log would then read the agent's ask as
    the person's to do.
    """
    said = text.lstrip()
    return said[:3].lower() == "you" and said[3:].lstrip()[:1] == ":"


# a Test line that says how its check went, as checklist_text.TEST_BOX reads one in a ticked box (`Test passed:`, `Test
# (you) failed:`): an ask's words can't start so (ASKED), since its step, ticked, would read as that check
TRIED = re.compile(r"(?i)Test(?:[ \t]*\([^)\n]{1,60}\))?[ \t]+(?:passed|failed):")


def is_tried_step(text: str) -> bool:
    """Whether a step's words start as the result of a test that was tried.

    TRIED is how such a line starts.
    """
    return bool(TRIED.match(text.lstrip()))


TYPING = ("ask", "moved")  # the kinds that make a thread typed: an ask, or a thread from before the record moved in


def is_moved(e: Mapping[str, object]) -> TypeGuard[Moved]:
    """Whether a line of a log is the one that moved an old task into the record.

    The line is one read from a log (read_open_events: whole, in its shape), and its kind is `moved`.
    """
    return e.get("kind") == "moved"


def is_typed(log: Iterable[Event]) -> bool:
    """Whether a task's log makes it a typed task, one recorded as asks, a plan and checks.

    It has an `ask` line, or a `moved` one (an old thread moved into the record). From its first, and for good.
    """
    return any(e["kind"] in TYPING for e in log)


def _fits(v: object, t: object, known: bool) -> bool:
    """Whether a field's value is what its shape says.

    SHAPES has the shapes. known: as _off's.
    """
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
    if t == TYPED_OR_OFF:
        return v is False or isinstance(v, str)
    if t == ASKED:
        return isinstance(v, str) and not is_persons_step(v) and not is_tried_step(v)
    if t == YOURS:
        return isinstance(v, str) and is_persons_step(v)
    if t == DAY:
        return isinstance(v, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", v) is not None
    if t == THREAD:
        return threadid.is_minted(v)
    if isinstance(t, str):
        return (
            all(parse_number(x, t[0]) is not None for x in v)
            if isinstance(v, list) and t[1:]
            else parse_number(v, t) is not None
        )
    if isinstance(t, list):
        return isinstance(v, list) and all(isinstance(x, dict) and not _off(x, t[0], known) for x in v)
    if not isinstance(t, dict) or not isinstance(v, dict):
        return False
    if list(t) != ["R"]:  # one record of that shape
        return not _off(v, t, known)
    return all(
        parse_number(k, "R") is not None and isinstance(x, dict) and not _off(x, t["R"], known) for k, x in v.items()
    )


def _off(d: Mapping[str, object], shape: Mapping[str, object], known: bool) -> str | None:
    """Return the name of the first field of a record that breaks its shape, or None.

    It's one missing, one of another type, or (known: a write) one the shape doesn't have. A field with nothing in it
    counts as left out, as it's written.
    """
    said = {k: v for k, v in d.items() if v is not None and v != ""}
    for name, t in shape.items():
        k = name.rstrip("?")
        if (k == name and k not in said) or (k in said and not _fits(said[k], t, known)):
            return k
    return next((k for k in sorted(said) if k not in shape and k + "?" not in shape), None) if known else None


def _unfit(event: Mapping[str, object], known: bool) -> str | None:
    """Return the name of the first field of a line that breaks its kind's rules, or None.

    It's one that isn't its shape's (_off): a typed kind's, a commit's typed fields, and the second thing a decision
    names (it's about one ask, check or question at most, and a commit or a PR only with its ask), or a commit or PR
    it names alone.

    None for a line that is whole, and for the kinds with no shape.
    """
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


def wrong_field(event: Mapping[str, object], kinds: tuple[str, ...]) -> str | None:
    """Name the field that stops a line of any log being written, or None when it can be.

    Only its name is given: no kind of kinds, no maker, or a number, which is the log's to give.

    The chat log's first check (chatlog); the thread log's is _wrong, which adds its kinds' shapes.
    """
    if event.get("kind") not in kinds:
        return "kind"
    if not event.get("by") or "n" in event:
        return "n" if event.get("by") else "by"
    return None


def _wrong(event: Mapping[str, object]) -> str | None:
    """Name the field that stops an event being written to a task's log, or None when it can be.

    Only its name is given (an event can hold a commit's subject): no kind of KINDS, no maker, a number, which is the
    log's to give, a chat's ID that isn't one (_sid) or a commit's that isn't one (_hex), so neither holds words, or a
    field that isn't its kind's shape's (_unfit).
    """
    first = wrong_field(event, KINDS)
    if first:
        return first
    if event.get("sid") and not _sid(event.get("sid")):
        return "sid"
    return _unfit(event, True)


def check_event(event: Mapping[str, object]) -> Mapping[str, object]:
    """Return the event if it fits its kind's shape, else raise ValueError naming the wrong field."""
    wrong = _wrong(event)
    if wrong:
        raise ValueError(f"not a thread event: its `{wrong}`")
    return event
