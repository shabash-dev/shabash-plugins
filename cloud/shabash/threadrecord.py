"""Work out a task's whole record from its log alone, and say what each call to change it lacks.

The task is a typed thread (docs/THREAD-RECORD.md step 3). Its record is its asks, each with its state, its checks,
each with its last result, its questions and answers, its latest plan and its decisions, worked out from the log's
lines each time and stored nowhere.

A thread is typed from its first `ask` line, or its `moved` one (is_typed), and never changes; every other thread is
read as today, and nothing here is asked about it. A thread from before the record is moved in by one `moved` line
(docs/THREAD-RECORD.md step 6): what its old files said, kept as data, is where fold_events starts it, and each of its
asks goes by the ordinary rules from the first later line that names it. Shabash gives every ID in a typed log
(mint_ids: R an ask, Q a question, C a check, D a decision, K a risk), while the log is the writer's alone, so two
writers never give one ID to two things and nothing is ever matched by its words.

fold_events reads the lines once, in the order they stand in the log, never by a clock and never by a line's own number:
a result counts for its ask when its line comes after the last commit line that names the ask, whatever either says of
the time. A line that was left out (the log's lock held, a full disk) is a result or a commit the record doesn't
have. A missing pass reads as less done. A missing fail, or a commit line missed after a pass, would read as more
done than it is until its line is there: the commit hook writes a commit's missed line at the thread's next event
after the pass, so the ask then reads rerun. Nothing reads a typed thread but through Record: what
each call refuses, the three files, the helper's answers and the Work tab.

list_missing decides, from a call's own words and the Record, whether each of the helper's five calls is refused, and
names each thing it lacks by its ID; format_refusal is the one line the helper then answers with.

Standalone (itertools, kinds, levers and threadlog, which the hooks and the receipt carry a copy of), so they carry a
copy of this too (plugin/hooks/threadrecord.py and plugin/scripts/threadrecord.py, made by mac/build.sh).
"""

from __future__ import annotations

import itertools, json, os, re, subprocess

import base  # times read as epoch seconds

import ghrepo  # a renamed repo's name now
import kinds  # the closed sets a call's words come from
import levers  # how many asks, and how long each
import threadlog  # the log's lines, its typed kinds and what an ID is
import flags, own, programpaths, programruns

TYPE_CHECKING = False  # never true when it runs: the hooks carry this file and load no typing
if TYPE_CHECKING:
    from typing import Callable, Iterable, Iterator, Mapping, Optional, TypedDict

    from records_carried import (
        Changed,  # a decision that changed an ask: its ID, words and why
        ReviewComment,  # a PR's review comment
        StepPR,  # a thread's own PR that did an ask's work
    )

    Files = Callable[[str], Optional[Mapping[str, str]]]  # a commit's changed files by its ID (Outside.files)
    # an open PR's head, its jobs and their pages (cistate.pr_heads)
    Heads = Callable[[str], Optional[tuple[str, Mapping[str, str], Mapping[str, str]]]]
    Ancestry = Callable[[str, str], Optional[bool]]  # whether a commit is in another, by their IDs (Outside.ancestry)

    class Facts(TypedDict):
        """What checking a call needs and the task's record doesn't hold, each answered by the caller.

        Each is answered for one thing an agent named, so list_missing reads no file and no git.

        The helper passes them, from the chat's folder, Shabash's guide (standards.find_rule_ids) and the repo's own
        docs.
        """

        in_repo: Callable[[str], bool]  # whether a folder an ask's plan names lies inside the chat's repo: asked only
        # of a plain relative path (_plain), so it answers nothing else of it
        old: bool  # the chat's thread has a list but its log isn't typed: it was started before the record
        standard: Callable[[str], bool]  # whether the guide has a standard of that id
        guide: str  # the guide's first page, as the agent reads it (~): where a plan's standards are named
        doc: Callable[[str], bool]  # whether the repo's docs have a section of that name
        file: Callable[[str], bool]  # whether the thread's repo tracks a file of that name (`theme.json`), anywhere
        folder: Callable[[str], bool]  # whether a folder at the top of the thread's repo holds a tracked file (`web`)
        sections: Callable[[], list[str]]  # the repo's docs sections a plan may name, asked only on a wrong one
        rules: Callable[[], list[str]]  # the guide's standards a plan may name, by id, asked only on a wrong one
        said_at: str  # when the person last sent a message in the chat (turns.SAID), "" when none is known
        claim: Callable[[], Optional[str]]  # why the commit or PR add_decision names, when the thread's record doesn't
        # have it, can't be claimed for the thread (claims.look), in the words its refusal ends on. None when it can
        repos: list[str]  # in a chat started in a folder of repos, the thread's repos, by folder name: a plan's
        # folder starts with one of them there (`api/db`). None for a chat inside a repo

    Spec = threadlog.Spec  # each part as last given, from the `spec` lines save_task writes

    class Ask(TypedDict):
        id: str  # R<n>
        text: str  # its words, as last given (a reworded ask keeps its ID)
        plain: bool  # they were read for code as its line was saved: False for one saved before, or
        # the person's, whose words an agent's call that sends them again never has read
        type: Optional[kinds.StepKind]  # None only for a moved ask whose old step said no kind
        state: kinds.AskState
        started: bool  # a `started` line names it, since the last decision that said it's Not finished
        made: bool  # its work is on record: a commit or PR that counts for it, newer than that decision (_Lines.worked)
        changed: Optional[Changed]  # the last decision that names it and closes nothing: what it gives changed after
        # it was planned. None for none, and once it's done or closed
        needs_commit: bool  # in progress with all but its commit: started, planned, each check that holds it passed
        commits: list[str]  # this thread's commits that name it (`ask` or `touches`, or a decision names it with
        # this ask), in the order first stamped
        pr: Optional[StepPR]  # the thread's own PR the last decision naming it with a PR says did its work, which then
        # counts as its commits: None for none
        result: Optional[kinds.StepResult]  # the decision that ended it: one of kinds.DECISION_RESULTS
        why: Optional[str]  # that decision's why
        decision: Optional[str]  # that decision's ID
        said: Optional[str]  # and its words: the answer, for one that says Answered
        unfinished: Optional[str]  # why the last decision said it's Not finished, while it isn't done or closed since
        # a moved ask (the `moved` line's), each False or None for any other:
        moved: bool  # no later line names it yet, so its state is the old list's: done if ticked, else todo
        dropped: bool  # taken off the old list and not yet agreed: holds the thread until a decision says Not doing,
        # and goes back on the list at one with no result (keeps_thread_open)
        own: bool  # Shabash's own step on the old list, never the work: it never holds the thread
        until: Optional[str]  # the day (YYYY-MM-DD) its old step waited for
        now: Optional[str]  # its old step's Now and Cause lines
        cause: Optional[str]

    class Check(TypedDict):
        """A check as its plan saved it, with its last result.

        It has its id C<n>, its ask R<n>, its text and whose it is: agent, you or team.
        """

        id: str
        ask: Optional[str]  # None only for a moved check the old spec tied to no one step
        text: str
        whose: kinds.CheckWhose
        way: Optional[kinds.CheckWay]  # an agent's: how it's run (a check saved before ways were asked: command)
        run: Optional[str]  # and what: the test's ID, the CI job's name or the command (before: None, none said)
        plain: bool  # its words were read for code as its plan was saved: False for one saved before
        state: kinds.CheckState  # closed: a decision closed it, and it holds nothing
        passed: Optional[bool]  # its last result; None for none, or an Undo
        stale: bool  # state is rerun: that result is older than its ask's last commit, or a pass that was dirty
        flaky: bool  # on the commit of its last result, a clean pass and a clean fail both stand (state as the last)
        changed: bool  # one of the thread's own commits changed the file its run names (run_file, fold_events's files)
        jobs: Optional[list[str]]  # a CI check whose job its PR's head doesn't report: the jobs it does (_by_ci)
        url: Optional[str]  # a CI check's result: its job's page on GitHub, where GitHub gave one (_by_ci)
        # who made that result: threadlog.YOU, or threadlog.name_agent(name); for a carried one, the run's
        by: Optional[str]
        sha: Optional[str]  # the commit its folder was on at that run
        dirty: bool  # tracked files had uncommitted changes at that run
        files: list[threadlog.Seen]  # and those files, by their names' hashes, as a dirty pass saw them
        carried_from: Optional[
            int
        ]  # the line of the pass Shabash carried to that result's commit (check_runs.carry_passes)
        n: Optional[int]  # that result's line
        at: Optional[str]  # and its time
        agent: Optional[str]  # the subagent that ran it, by Claude Code's ID for it, as a commit line names one
        problem: Optional[str]  # a moved check's: what went wrong, as its old line said
        until: Optional[str]  # and the day it comes up

    class Question(TypedDict):
        id: str  # Q<n>
        text: str  # a moved question's: its `You:` step's words whole
        pick: Optional[str]  # what the agent would pick; None for a moved question, whose words hold it
        button: Optional[str]  # the word on its button, which asks the agent to go on with the pick; None for none
        ask: Optional[str]  # the ask it's about
        answer: Optional[str]  # None while it's open
        by: Optional[str]  # who gave the answer: you (the card), or the agent passing on what you said

    class Commit(TypedDict):
        sha: str  # a rebased or amended commit's newest copy
        first: str  # the sha it was first stamped under: the one ID its copies share (threadlog.commit_of)
        ids: list[str]  # every sha it has had, first then each copy's as the log gave them: a review comment names
        # the one it was made on (threadview.steps_with_commits)
        ask: Optional[str]  # the ask last started in its chat when it was made, as last stamped
        touches: list[str]  # the asks whose folders hold a file it changed
        asks: list[str]  # the asks it counts for: both of those and each ask a decision names it with, but for an ID
        # the log never gave an ask
        outside: bool  # it changed a file in no ask's folders
        brought: bool  # its first line says it's a merge, or another commit's work carried here (commit_asks); never a
        # rebase's copy of a commit the log never had, which is the thread's own
        added: Optional[int]  # the lines it added, as its newest copy's line says (commit_asks); None for a merge,
        # and for a copy or a stamp that didn't count them
        removed: Optional[int]  # and removed
        n: int  # the number of the last line that changed it: its stamp, or its newest copy's

    class Record(TypedDict):
        """A task as its log gives it.

        fold_events makes it.

        Every list is in ID order, commits and decisions in the order written.
        """

        typed: bool  # the log has an `ask` line; when it hasn't, read the thread as today and nothing else here
        title: Optional[str]  # the thread's name and short name, as last given (`named`)
        short: Optional[str]
        spec: Spec
        work: Optional[kinds.ThreadWork]  # question, fix or change (`sized`); fixed once an ask has a commit
        ignored: bool  # only files git ignores: an ask is done by its checks, with no commit
        owner: Optional[str]  # the rest of `sized`, each as last given
        follows: Optional[str]
        company: Optional[str]
        route: Optional[kinds.TaskRoute]  # where its PR goes, and why (`sized`): the first given, as a list keeps it
        scope: Optional[str]
        repos: list[str]
        asks: list[Ask]  # each with its state: the list's tick is done or closed, nothing else
        checks: list[Check]  # every check a plan saved, its ask and whose as first saved, with its last result
        questions: list[Question]
        # the last `plan` line, whole: asks (folders, by ask), approach, decisions,
        # turned_down, risks, no_risks, cost, reuses, standards, docs, cause. Its checks are `checks`
        plan: Optional[threadlog.Event]
        plans: list[int]  # every `plan` line's number, in the order saved: a saved plan's ID is its line's
        approved: Optional[int]  # the last plan the person approved (an `approved` line), by its line's number
        yes_words: str  # how the message taken as that yes starts, "" for a line from before they were kept
        reads: list[
            threadlog.Event
        ]  # every `read` line whole, in the order written: what each plan's reader made of it
        unanswered: list[threadlog.Event]  # every `reading` line with no `read` line of its reader for its plan:
        # stopped, or still reading
        decisions: list[threadlog.Event]  # every `decision` line: id, text, why, result, and the one thing it names
        # (ask, check, question or commit)
        ids: dict[str, list[str]]  # every ID the log ever gave, in order, by its letter (each of threadlog.LETTERS):
        # one a later plan left out (a decision's, a risk's) is still in the log
        commits: list[Commit]  # this thread's commits now: one stamped again for another thread is left out
        # the open asks (not done or closed, not a question's or Research: answered, never planned, _answered) the
        # last `plan` line has no part for; with no plan, every one of them. What the hold before a tracked file's
        # edit reads, which holds them only once plan_needed
        unplanned: list[str]
        # whether its asks need a saved plan to be started and done: with Plan before coding on, a change grown past levers.PLAN_LINES
        # (_Lines.needs_plan)
        plan_needed: bool
        # the thread's commits now that aren't brought, and changed a file outside every ask's folders or count for no
        # ask, that no decision names (add_decision's commit, with its ask): what Shabash asks a decision for
        undecided: list[Commit]
        # a moved thread's, from its last `moved` line (None, [] for any other): that line's number, the old list's
        # Follow-up lines not taken into the steps (each by its place, started as its own task or not, and the
        # branch it was started on), In review, its Hand-off, Proof and task lines, the spec and plan as the drawer
        # read them, and the plan's open boxes
        moved: Optional[int]
        follow_up: list[FollowUp]
        review: list[threadlog.MovedLine]
        handoff: Optional[str]
        proof: Optional[str]
        task: Optional[str]
        doc: Optional[threadlog.MovedDoc]
        plan_open: list[dict[str, str]]
        # a moved thread's `You:` steps taken off and not agreed, words whole, each by its place: each holds the thread
        # as a dropped ask does, until a decision names its place (decided) or a later move
        dropped_lines: list[DroppedLine]
        order: list[str]  # a moved thread's old list's steps by their IDs, in its order: its questions among its asks
        # the PR a moved thread's list was put away with, by its `pr` line the move marked merged; None for none
        merged_in: Optional[int]
        pr_url: Optional[str]  # its PR's address, by its last `pr` line: how its CI is found (cistate.pr_heads)
        prs: list[int]  # every PR its `pr` lines name, in the order first named: what a decision's `pr` may be
        pr_pages: dict[
            int, str
        ]  # each of those PRs' address, where a `pr` line gave one: a decision names it by either
        ci_jobs: Optional[list[str]]  # the jobs a CI check's run must be one of (ci_jobs); None: any is let through
        # its PRs' review comments as GitHub last gave them, in GitHub's order, by PR number (its last `reviewed` line)
        reviews: dict[int, list[ReviewComment]]

    class DroppedLine(TypedDict):
        at: int  # its place in the `moved` line's dropped_lines, which never changes: what Drop it sends back
        text: str
        decided: bool  # a decision named its place (Drop it, Put it back): it no longer holds the thread

    class FollowUp(TypedDict):
        at: int  # its place in the `moved` line's follow_up
        text: str
        started: bool  # started as its own task (the old list's `[>]`, or a taken_up line naming a thread or branch)
        branch: Optional[str]


NOT_FINISHED = "Not finished"  # a decision's result that opens an ask again (_Lines.unfinished)
NOT_DONE = ("Not doing", "Not a bug")  # a decision's result that closes an ask; Answered finishes a question's
DONE = "Done"  # a decision's result for an ask whose work was live before the task: done, with no commit of its own


def keeps_thread_open(ask: Ask) -> bool:
    """Whether an ask keeps its task open.

    It does when it isn't Shabash's own step, and is either dropped and not yet agreed, or neither done nor closed.
    """
    return not ask["own"] and (ask["dropped"] or ask["state"] not in ("done", "closed"))


def _ids(d: Mapping[str, object]) -> Iterator[object]:
    """Every ID a line holds, whatever its kind: its own, and those of its checks, decisions and risks."""
    yield d.get("id")
    for part in ("checks", "decisions", "risks", "asks", "questions"):  # a moved line's asks and questions are lists
        items = d.get(part)
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict):
                yield item.get("id")


def mint_ids(log: int, letter: str) -> Iterator[str]:
    """Give the next unused IDs of one letter in a task's log, in order.

    The letter is one of threadlog.LETTERS, and they go on from its highest in the open log plus 1.

    next() for each new thing of one line (a plan's checks). The highest is read from every line that holds a record,
    also one this build passes over (a newer build's kind, an ask of a type it doesn't know), so an older build never
    gives an ID a newer one's line holds. Only inside threadlog.append_made's make, where the log is the writer's
    alone until the line is written; an iterator kept past it gives IDs another writer may have. Cost: one read and
    parse of the whole log a call, a typed thread's being tens of lines. Raises ValueError for a letter that names
    nothing.
    """
    if len(letter) != 1 or letter not in threadlog.LETTERS:
        raise ValueError("not an ID's letter")
    top = max(
        (threadlog.parse_number(i, letter) or 0 for d in threadlog.read_open_records(log) for i in _ids(d)), default=0
    )
    return (f"{letter}{n}" for n in itertools.count(top + 1))


def _in_order(ids: Iterable[str]) -> list[str]:
    return sorted(ids, key=lambda i: threadlog.parse_number(i, i[:1]) or 0)


class _Commits:
    """The commits a task's log names, each with the asks it counts for.

    They're fold_events's, by the sha first stamped (threadlog.commit_of), and
    each ask has the place in the log of the line that last changed it.

    A rebase's copy (copy_of) is a change to every ask its original names, and so is a commit that left for another
    thread coming back. One stamped again as it was changes nothing but the asks it newly names: the same commit holds
    the same files. A decision that names a commit with an ask (decide) makes the commit count for that ask, from the
    line that last changed it.
    """

    def __init__(self) -> None:
        self.kept: dict[str, Commit] = {}
        self.asks: dict[str, dict[str, int]] = {}
        self.placed: dict[str, int] = {}  # the place of the line that last changed each commit: its stamp, a copy's
        self.original: dict[str, str] = {}
        self.taken: set[str] = set()
        self.decided: set[str] = set()  # the commits a decision names
        # the place each commit was first stamped at, when it was made here: not a merge, a carried commit or a copy
        self.born: dict[str, int] = {}
        self.claimed: dict[tuple[str, str], int] = {}  # the place of the last decision naming each commit and ask

    def take(self, e: threadlog.Event, place: int) -> None:
        first, back = threadlog.commit_of(e, self.original, self.taken)
        if e.get("taken"):
            return
        if first not in self.kept:  # a merge or a carried commit is one from its first line: a copy is its original
            # a rebase's copy of a commit the log never had is the thread's own work, whatever its line says
            brought = bool(e.get("brought")) and not e.get("copy_of")
            self.placed[first] = place
            if not (e.get("brought") or e.get("copy_of")):
                self.born[first] = place
            self.kept[first] = {
                "sha": e["sha"],
                "first": first,
                "ids": [first],
                "ask": None,
                "touches": [],
                "asks": [],
                "outside": False,
                "brought": brought,
                "added": None,
                "removed": None,
                "n": e["n"],
            }
        c = self.kept[first]
        c["sha"] = e["sha"]
        if e["sha"] not in c["ids"]:
            c["ids"].append(e["sha"])
        if e.get("ask"):
            c["ask"] = e["ask"]
        c["touches"] = _in_order({*c["touches"], *e.get("touches", [])})
        asks = self.asks.setdefault(first, {})
        if e.get("copy_of") or back:
            c["n"], self.placed[first] = e["n"], place
            asks.update(dict.fromkeys(asks, place))
        for a in (e.get("ask"), *e.get("touches", [])):
            if a:
                asks.setdefault(a, place)
        if e.get("outside"):
            c["outside"] = True
        if "added" in e or e.get("copy_of"):  # a copy's lines are its own: none, when its line counted none
            c["added"], c["removed"] = e.get("added"), e.get("removed")

    def decide(self, sha: str, ask: str, place: int) -> None:
        """Count a commit for an ask because a decision names the two together.

        sha is any of the commit's IDs, place the decision's in the log.

        A sha the log has no line for is passed over.
        """
        first = self.original.get(sha, sha)
        if first in self.kept:
            self.decided.add(first)
            self.asks[first].setdefault(ask, self.placed[first])
            self.claimed[first, ask] = place

    def made_since(self, ask: str, place: int) -> bool:
        """Whether a commit this thread has now counts for an ask, and was made or named for it after a place.

        An older commit stamped again, amended or rebased is still the older one.
        """
        return any(
            ask in asks and max(self.born.get(first, 0), self.claimed.get((first, ask), 0)) > place
            for first, asks in self.asks.items()
            if first not in self.taken
        )

    def named(self) -> bool:
        """Whether a commit this thread has now names an ask."""
        return any(asks and first not in self.taken for first, asks in self.asks.items())

    def now(self, given: Mapping[str, object]) -> tuple[list[Commit], dict[str, list[tuple[int, str]]], list[Commit]]:
        """Return the task's commits now, those of each ask, and those nobody has decided on.

        They're (the thread's commits; for each ask of given, the asks the log gave, (the place of the line that last
        changed it, the sha) of each of its commits; those commits that are undecided, as Record says).
        """
        out: list[Commit] = []
        by_ask: dict[str, list[tuple[int, str]]] = {}
        undecided: list[Commit] = []
        for first, c in self.kept.items():
            if first not in self.taken:
                mine = {a: at for a, at in self.asks[first].items() if a in given}
                out.append({**c, "asks": _in_order(mine)})
                for a, at in mine.items():
                    by_ask.setdefault(a, []).append((at, c["sha"]))
                if not c["brought"] and (c["outside"] or not mine) and first not in self.decided:
                    undecided.append(out[-1])
        return out, by_ask, undecided


class _Lines:
    """Everything a task's log lines made, by ID, gathered in one pass.

    The pass is fold_events's.

    Place counts the lines as they're folded: the one order anything here is compared by (a line's own `n` can repeat
    or run backwards in a log put together wrong).
    """

    def __init__(self) -> None:
        self.place = 0
        self.title: str | None = None
        self.short: str | None = None
        self.spec: Spec = {"problem": "", "success": "", "non_goals": [], "start": "", "before": "", "after": ""}
        self.sized: threadlog.Event = {}  # every `sized` line's fields, each as last given
        self.asks: dict[str, threadlog.Event] = {}  # each ask's last `ask` line
        self.questions: dict[str, Question] = {}
        self.checks: dict[str, threadlog.PlanCheck] = {}  # every check a plan saved
        self.planned: set[str] = set()  # the asks a saved plan names
        self.results: dict[str, list[tuple[int, threadlog.Event]]] = {}  # each check's results that stand, with places
        self.makers: dict[int, str] = {}  # who made each result, by its line's `n`: a carried one's maker is its run's
        self.closed: dict[str, threadlog.Event] = {}  # the first decision that closed each ask or check: it's final
        self.answered: dict[str, threadlog.Event] = {}  # the first decision that says Answered or Done, by its ask
        self.decisions: list[threadlog.Event] = []
        self.started: set[str] = set()
        # each ask whose last word was Not finished, with the place it was started again at, None until it is: only
        # work after that place finishes it
        self.unfinished: dict[str, int | None] = {}
        self.unfinished_why: dict[str, str] = {}  # and that word's why
        self.changed: dict[str, threadlog.Event] = {}  # the last decision with no result that names each ask
        self.ids: set[str] = set()  # every ID a line gave
        self.plan: threadlog.Event | None = None
        self.plans: list[int] = []
        self.approved: int | None = None
        self.yes_words = ""
        # each reader's `reading` line, by its agent's ID and the plan it read: a reader resumed for a later plan is
        # a second start
        self.reading: dict[tuple[str, int], threadlog.Event] = {}
        self.reads: list[threadlog.Event] = []
        self.grown = False  # a `grown` line: the change passed levers.PLAN_LINES with asks no plan had
        self.commits = _Commits()
        # a moved thread's last `moved` line, its asks and checks by ID, the moved asks a later line has named (each
        # by the ordinary rules from then), and its follow-ups taken up, by their places
        self.moved: threadlog.Moved | None = None
        self.moved_asks: dict[str, threadlog.MovedAsk] = {}
        self.moved_checks: dict[str, threadlog.MovedCheck] = {}
        self.ordinary: set[str] = set()
        self.taken: dict[int, threadlog.Event] = {}
        self.lines_decided: set[int] = set()  # the places of its steps taken off that a decision names
        self.merged_in: int | None = None
        self.pr_url: str | None = None
        self.merged: set[int] = set()  # the PRs a `pr` line says merged
        self.prs: dict[int, str | None] = {}  # each PR a `pr` line names, its address the first line's that had one
        self.by_pr: dict[str, int] = {}  # the PR the last decision naming each ask with a PR says did its work
        self.by_pr_at: dict[str, int] = {}  # and that decision's place
        # each PR's review comments, by its number: its last `reviewed` line's, as GitHub last gave them
        self.reviewed: dict[int, list[ReviewComment]] = {}

    def moved_in(self, e: threadlog.Moved) -> None:
        """Start the record from what an old task's files said, when it was moved into the log.

        It's a `moved` line: the old thread's asks, checks and questions, where every later line starts from.

        A later `moved` line (the list changed between the move and the new hooks) starts it again.
        """
        # the last move's asks and questions go, but those a later line reworded (a moved question has no pick)
        was = {q["id"] for q in (self.moved or {}).get("questions", [])}
        self.moved, self.ordinary, self.taken, self.lines_decided = e, set(), {}, set()
        self.asks = {i: a for i, a in self.asks.items() if a["kind"] != "moved"}
        self.questions = {i: q for i, q in self.questions.items() if i not in was or q["pick"] is not None}
        self.moved_asks = {a["id"]: a for a in e.get("asks", [])}
        self.moved_checks = {c["id"]: c for c in e.get("checks", [])}
        for a in e.get("asks", []):
            if a["id"] not in self.asks:  # as an ask line would say it, by the move
                said: threadlog.Event = {"n": e["n"], "at": e["at"], "by": e["by"], "kind": "moved", "id": a["id"]}
                self.asks[a["id"]] = {**said, "text": a["text"], **({"type": a["type"]} if "type" in a else {})}
        for c in e.get("checks", []):
            # its result, made at the move: older than any later commit that names its ask, and newer than none
            r: threadlog.Event = {"n": e["n"], "at": e["at"], "by": c.get("by") or e["by"], "check": c["id"]}
            self.results[c["id"]] = [(self.place, {**r, "passed": c["result"] == "passed"})] if "result" in c else []
        for q in e.get("questions", []):
            answer = "" if q["done"] else None  # its answer, when it has one, is inside its words
            self.questions[q["id"]] = {
                "id": q["id"],
                "text": q["text"],
                "pick": None,
                "button": None,
                "ask": None,
                "answer": answer,
                "by": None,
            }
        self.ids.update(
            x["id"] for part in (e.get("asks", []), e.get("checks", []), e.get("questions", [])) for x in part
        )

    def old(self, e: threadlog.Event) -> None:
        """Apply what a line does to a task moved in from before the record.

        A `moved` line starts it (again), a `taken_up` one takes a follow-up, and any line that names a moved ask puts
        it under the ordinary rules.
        """
        self.ordinary.update(a for a in self.names(e) if a in self.moved_asks)
        if threadlog.is_moved(e):
            self.moved_in(e)
        elif e["kind"] == "taken_up":
            self.taken.setdefault(e["follow_up"], e)
        elif e["kind"] == "decision" and isinstance(e.get("line"), int):
            self.lines_decided.add(e["line"])  # Drop it, or Put it back, which also wrote it as a question

    def needs_plan(self) -> bool:
        """Whether the task's asks need a saved plan.

        They do in a change, once its branch grew past levers.PLAN_LINES (a `grown` line), with Plan before coding on
        (R-plan-first's control), so turning it off asks for no plan in a change that grew before.

        A fix, a question and a small change need none.
        """
        if not (self.grown and self.sized.get("work") == "change"):
            return False
        import rulebook  # lazy: start-up

        return rulebook.Due().rule("R-plan-first") is not None

    def old_asks(self) -> set[str]:
        """Return a moved task's asks from before the record.

        They're its old list's, and the follow-ups taken into its steps.
        """
        return {*self.moved_asks, *(e["ask"] for e in self.taken.values() if e.get("ask"))}

    def names(self, e: threadlog.Event) -> list[str | None]:
        """List the asks a log line names.

        From such a line on, a moved ask leaves the old list's state: an ask line rewording it, a start, a commit, a
        result on one of its checks, a decision.
        """
        kind = e["kind"]
        if kind in ("ask", "started", "decision"):
            return [e.get("id") if kind == "ask" else e.get("ask")]
        if kind == "commit":
            return [e.get("ask"), *e.get("touches", [])]
        if kind == "result":
            return [(self.checks.get(e["check"]) or self.moved_checks.get(e["check"]) or {}).get("ask")]
        return []

    def answer(self, q: str | None, e: threadlog.Event) -> None:
        if q in self.questions:
            self.questions[q]["answer"], self.questions[q]["by"] = e["text"], e["by"]

    def saved(self, e: threadlog.Event) -> None:
        """Take in a saved plan, with its checks, decisions and risks.

        It's a `plan` line.

        A check's ask and whose are the first plan's that saved it: a later one rewords it, and says its way and run
        anew or keeps the saved ones.
        """
        self.plan = e
        self.plans.append(e["n"])
        self.planned.update(e["asks"])
        self.ids.update(c["id"] for c in e["checks"])
        self.ids.update(d["id"] for d in e.get("decisions", []))
        self.ids.update(k["id"] for k in e.get("risks", []))
        for c in e["checks"]:
            was = self.checks.get(c["id"])
            self.checks[c["id"]] = {**was, **c, "ask": was["ask"], "whose": was["whose"]} if was else c

    def decided(self, e: threadlog.Event) -> None:
        self.decisions.append(e)
        self.answer(e.get("question"), e)
        ask, result = e.get("ask"), e.get("result")
        if result == NOT_FINISHED:
            if ask:
                self.unfinished[ask], self.unfinished_why[ask] = None, e["why"]
                self.started.discard(ask)
                if ask in self.answered and self.answered[ask].get("result") == DONE:
                    del self.answered[ask]  # it was said Done and isn't
            return
        if ask and e.get("commit") and not result:  # one that closes or answers its ask ties no commit to it
            self.commits.decide(e["commit"], ask, self.place)
        if ask and e.get("pr") and not result:  # its PR stands for its commits: it says what was done, not changed
            self.by_pr[ask], self.by_pr_at[ask] = e["pr"], self.place
        elif ask and not result:
            self.changed[ask] = e
        elif ask and result:
            (self.closed if result in NOT_DONE else self.answered).setdefault(ask, e)
        elif result and e.get("check"):
            self.closed.setdefault(e["check"], e)

    def ran(self, e: threadlog.Event) -> None:
        """Take in a check's result, or an Undo that takes one back.

        It's a `result` line.

        An Undo (no pass or fail) takes back the last result its maker gave that check, so the check reads as the
        result before it; with none of theirs to take back it changes nothing.
        """
        stands = self.results.setdefault(e["check"], [])
        self.makers.setdefault(e["n"], e["by"])
        if e.get("passed") is not None:
            stands.append((self.place, e))
            return
        theirs = [i for i, (_, r) in enumerate(stands) if r["by"] == e["by"]]
        if theirs:
            del stands[theirs[-1]]

    def size(self, e: threadlog.Event) -> None:
        """Take in what kind of work the task is and where its PR goes.

        It's a `sized` line.

        The work is fixed once an ask has a commit: a line that would change it then is passed over. The route is
        fixed once given, with its scope, as listheader.set_route keeps a list's.
        """
        work = self.sized.get("work")
        if work is None or e.get("work", work) == work or not self.commits.named():
            given: threadlog.Event = {**e}
            if "route" in self.sized:
                given.pop("route", None), given.pop("scope", None)
            self.sized.update(given)

    def looked(self, e: threadlog.Event) -> None:
        """Take in a plan's reader starting, or what it found.

        A `reading` line (the first for each agent and plan is kept) or a `read` one (each kept).
        """
        if e["kind"] == "reading":
            self.reading.setdefault((e["agent"] or "", e["plan"]), e)
        else:
            self.reads.append(e)

    def on_github(self, e: threadlog.Event) -> None:
        """Take in what GitHub said of a PR: its page and whether it merged, or its review comments.

        It's a `pr` line (the PR merged in, and its page) or a `reviewed` one (the comments, the last kept).
        """
        if e["kind"] == "reviewed":
            self.reviewed[e["number"]] = e.get("comments", [])
        elif e.get("taken"):  # it was another thread's: claimed there (claims), so it's none of this one's
            url = self.prs.pop(e["number"], None)
            self.pr_url = None if self.pr_url and self.pr_url == url else self.pr_url
        else:
            if e.get("merged"):
                self.merged_in = e["number"]
                self.merged.add(e["number"])
            self.pr_url = e.get("url") or self.pr_url
            self.prs[e["number"]] = self.prs.get(e["number"]) or e.get("url")

    def described(self, e: threadlog.Event) -> None:
        """Take the line that names the task or gives its product spec.

        Each spec part a save gives replaces that part; one it leaves out stays."""
        if e["kind"] == "named":
            self.title, self.short = e.get("title"), e.get("short") or self.short
            return
        had = self.spec
        self.spec = {
            "problem": e.get("problem", had["problem"]),
            "success": e.get("success", had["success"]),
            "non_goals": e.get("non_goals", had["non_goals"]),
            "start": e.get("start", had["start"]),
            "before": e.get("before", had["before"]),
            "after": e.get("after", had["after"]),
        }

    def asked(self, e: threadlog.Event) -> None:
        """Keep a question, reworded or new: a reworded one keeps its answer."""
        was = self.questions.get(e["id"])
        said, by = (was["answer"], was["by"]) if was else (None, None)
        q: Question = {
            "id": e["id"],
            "text": e["text"],
            "pick": e.get("pick"),
            "button": e.get("button"),
            "ask": e.get("ask"),
            "answer": said,
            "by": by,
        }
        self.questions[e["id"]] = q

    def went_on(self, e: threadlog.Event) -> None:
        """Keep an ask started, or the plan the person approved and how the message taken as their yes starts."""
        if e["kind"] == "started":
            self.started.add(e["ask"])
            if e["ask"] in self.unfinished and self.unfinished[e["ask"]] is None:
                self.unfinished[e["ask"]] = self.place
        else:
            self.approved = e["plan"]
            self.yes_words = str(e.get("words") or "")

    def worked(self, ask: str, shas: list[str]) -> bool:
        """Whether an ask's work is on record, as one of its commits or the PR a decision says did it.

        shas is its commits. For one said Not finished, only a commit or PR made or named for it since it was started
        again.
        """
        if ask not in self.unfinished:
            return bool(shas) or ask in self.by_pr
        since = self.unfinished[ask]
        return since is not None and (self.commits.made_since(ask, since) or self.by_pr_at.get(ask, 0) > since)

    def take(self, e: threadlog.Event) -> None:
        self.place += 1
        self.old(e)
        kind = e["kind"]
        if kind in ("ask", "question", "decision"):
            self.ids.add(e["id"])
        if kind in ("named", "spec"):
            self.described(e)
        elif kind == "sized":
            self.size(e)
        elif kind == "ask":
            self.asks[e["id"]] = e
        elif kind == "question":
            self.asked(e)
        elif kind == "answer":
            self.answer(e["q"], e)
        elif kind == "plan":
            self.saved(e)
        elif kind in ("started", "approved"):
            self.went_on(e)
        elif kind == "decision":
            self.decided(e)
        elif kind == "result":
            self.ran(e)
        elif kind == "commit" and e.get("sha"):
            self.commits.take(e, self.place)
        elif kind in ("pr", "reviewed"):
            self.on_github(e)
        elif kind in ("reading", "read"):
            self.looked(e)
        elif kind == "grown":
            self.grown = True


def fold_events(
    events: Iterable[threadlog.Event],
    files: Optional[Files] = None,
    heads: Optional[Heads] = None,
    ancestry: Optional[Ancestry] = None,
    outside: Optional[Outside] = None,
) -> Record:
    """Return a thread's Record from its log's lines, read in one pass in the order given.

    The order is the log's own, top to bottom; earlier and later are places in that pass, never a line's `n`. Each
    ask's state is _ask's (the table above it). A check's last result is the last that stands: an Undo takes back its
    maker's last. A line about an ID the log never gave (its own line was left out) is passed over. unplanned and
    undecided are read from the same pass (Record).

    A moved thread starts from its `moved` line: each of its asks done if the old list ticked it, else todo, until a
    later line names it (moved_in, names); its checks' results count as made at the move, so a later commit that
    names the ask makes them rerun. Until the thread is sized a fix or a change, a moved ask needs no plan, nor a
    follow-up the person took into its steps, as the old thread had none of the record's: nothing holds it before its
    first edit, and a commit and its checks do it.

    files: each commit's changed files by its ID, for a check whose run names a file (run_file): one the thread's own
    commits deleted last is failed, as it can no longer run; one they changed is marked changed. By default read from
    git in the ticked repos of the projects its commit lines name (Outside.files), so every caller's record says the
    same; a test gives its own. heads: an open PR's head and its jobs, by the PR's address, for a CI check (_by_ci); by
    default GitHub's last answers as the app keeps them (cistate.pr_heads), the same way. ancestry: whether one commit
    is in another, by default git's in the same repos. outside: what answers all three by default, given by a caller
    that keeps the record and asks it later whether the answers still hold (Outside.holds).
    """
    log, projects = _read_log(events)
    outside = outside or Outside(base.data_home())
    outside.projects = frozenset(projects)
    files, heads, ancestry = files or outside.files, heads or outside.heads, ancestry or outside.ancestry
    kept, by_ask, undecided = log.commits.now(log.asks)
    checks, held = _checks(log, by_ask, kept, files, heads, ancestry)
    asks = [_ask(log, i, [sha for _, sha in by_ask.get(i, [])], held.get(i, [])) for i in _in_order(log.asks)]
    return _record(log, asks, checks, kept, undecided, heads, ancestry)


def _read_log(events: Iterable[threadlog.Event]) -> tuple[_Lines, set[str]]:
    """Return the log's lines taken in order, and the projects its commits were made in, by key."""
    log = _Lines()
    projects: set[str] = set()  # where the default files are read
    for e in events:
        log.take(e)
        if e.get("kind") == "commit" and e.get("repo"):
            projects.add(str(e.get("repo")))
    return log, projects


def _checks(
    log: _Lines,
    by_ask: Mapping[str, list[tuple[int, str]]],
    kept: list[Commit],
    files: Optional[Files],
    heads: Heads,
    ancestry: Ancestry,
) -> tuple[list[Check], dict[str, list[Check]]]:
    """Return the thread's checks, each with its state, and each ask's checks that hold it.

    Only the agent's checks that no decision closed hold an ask. A moved check keeps its day, and what went wrong
    while its result is still the move's.
    """
    checks: list[Check] = []
    held: dict[str, list[Check]] = {}
    for cid in _in_order({*log.checks, *log.moved_checks}):
        stands = log.results.get(cid)
        c: threadlog.PlanCheck | threadlog.MovedCheck = log.checks.get(cid) or log.moved_checks[cid]
        # a commit the check ran on changed nothing since, though its line came later: a claim's does (claims)
        ran_on = stands[-1][1].get("sha") if stands else None
        its = by_ask.get(c.get("ask") or "", [])
        changed = max((at for at, sha in its if not ran_on or sha != ran_on), default=0)
        changed = max(changed, log.unfinished.get(c.get("ask") or "") or 0)  # a result from before it was started again
        check = _check(c, stands or [], cid in log.closed, changed, log.makers)
        if files is not None:
            _by_commits(check, kept, files)
        _by_ci(check, heads, log.pr_url, kept, ancestry)
        was = log.moved_checks.get(cid)
        if was:
            check["until"] = was.get("until")
            moved_fail = log.moved and stands and stands[-1][1]["n"] == log.moved["n"] and check["state"] == "failed"
            check["problem"] = was.get("problem") if moved_fail else None
        checks.append(check)
        if check["whose"] == "agent" and check["state"] != "closed" and check["ask"]:
            held.setdefault(check["ask"], []).append(check)
    return checks, held


def _unplanned(log: _Lines, asks: list[Ask]) -> list[str]:
    """Return each ask still open that a plan must cover and no saved plan names.

    Not a question's or a Research one, nor the person's own or a dropped one; a moved ask needs no plan until the
    thread is sized.
    """
    parts = (log.plan or {}).get("asks", {})
    if log.sized.get("work") is None:
        parts = {**parts, **dict.fromkeys(log.old_asks(), {})}
    planless = [a["id"] for a in asks if _answered(log, log.asks[a["id"]])]  # a question's asks, and Research ones
    return [
        a["id"]
        for a in asks
        if a["state"] not in ("done", "closed")
        and a["id"] not in planless
        and a["id"] not in parts
        and not (a["own"] or a["dropped"])
    ]


def _record(
    log: _Lines,
    asks: list[Ask],
    checks: list[Check],
    kept: list[Commit],
    undecided: list[Commit],
    heads: Heads,
    ancestry: Ancestry,
) -> Record:
    """Return the Record from the log's lines read, its asks and checks with their states, and its commits."""
    sized = log.sized
    m: threadlog.Moved = log.moved or {}
    answered = {(r["agent"], r["plan"]) for r in log.reads}  # each reader's start that has its return, by its plan
    return {
        "typed": bool(log.asks) or log.moved is not None,
        "title": log.title,
        "short": log.short,
        "spec": log.spec,
        "work": sized.get("work"),
        "ignored": sized.get("ignored", False),
        "owner": sized.get("owner"),
        "follows": sized.get("follows"),
        "company": sized.get("company"),
        "route": sized.get("route"),
        "scope": sized.get("scope"),
        "repos": sized.get("repos", []),
        "asks": asks,
        "checks": checks,
        "questions": [log.questions[i] for i in _in_order(log.questions)],
        "plan": log.plan,
        "plans": log.plans,
        "approved": log.approved,
        "yes_words": log.yes_words,
        "reads": log.reads,
        "unanswered": [e for k, e in log.reading.items() if k not in answered],
        "decisions": log.decisions,
        "ids": {x: _in_order(i for i in log.ids if i[:1] == x) for x in threadlog.LETTERS},
        "commits": kept,
        "plan_needed": log.needs_plan(),
        "unplanned": _unplanned(log, asks),
        "undecided": undecided,
        "moved": m.get("n"),
        "follow_up": _follow_up(log, m),
        "review": m.get("review", []),
        "handoff": m.get("handoff"),
        "proof": m.get("proof"),
        "task": m.get("task"),
        "doc": m.get("doc"),
        "plan_open": m.get("plan_open", []),
        "merged_in": log.merged_in,
        "pr_url": log.pr_url,
        "prs": list(log.prs),
        "pr_pages": {n: url for n, url in log.prs.items() if url},
        "ci_jobs": ci_jobs(heads(log.pr_url) if log.pr_url else None, kept, ancestry),
        "reviews": log.reviewed,
        "dropped_lines": [
            {"at": at, "text": t, "decided": at in log.lines_decided} for at, t in enumerate(m.get("dropped_lines", []))
        ],
        "order": m.get("order", []),
    }


def _follow_up(log: _Lines, m: threadlog.Moved) -> list[FollowUp]:
    """List a moved task's follow-ups that weren't taken into its steps, each by its place.

    Those started as their own task (the old list's, and a taken_up line's) are said so.
    """
    started = {s.get("at"): s.get("branch") for s in m.get("started", [])}
    out: list[FollowUp] = []
    for at, text in enumerate(m.get("follow_up", [])):
        taken = log.taken.get(at)
        if not (taken and taken.get("ask")):
            branch = started.get(at) or (taken.get("branch") if taken else None)
            out.append({"at": at, "text": text, "started": at in started or bool(taken), "branch": branch})
    return out


def _check(
    c: threadlog.PlanCheck | threadlog.MovedCheck,
    stands: list[tuple[int, threadlog.Event]],
    closed: bool,
    changed: int,
    makers: Mapping[int, str],
) -> Check:
    """Build a saved check's record, with its state worked out from its results that stand.

    Each result is its place in the log and its line, the last the check's own.

    Changed: the place of the line that last changed its ask's commits, 0 for none. makers: who made each result, by
    its line's `n`, for a carried result's run. Flaky when, on the commit its last result ran on, a pass and a fail
    both stand, each run with no uncommitted changes, so both ran on that commit's files alone; its state is still its
    last result's, since what changed between the two may be outside git (a program installed, a server started). A
    run with changes ran on other files, and a fail keeps no record of which (check_runs), so it is never compared; a
    result on another commit is another test.
    """
    at, r = stands[-1] if stands else (0, None)
    carried = r.get("carried_from") if r else None
    passed = r.get("passed") if r else None
    stale = r is not None and (at < changed or (passed is True and r.get("dirty", False)))
    sha = r.get("sha") if r else None
    clean = {e.get("passed") for _, e in stands if sha and e.get("sha") == sha and not e.get("dirty")}
    flaky = clean == {True, False}
    state: kinds.CheckState = (
        "closed" if closed else "todo" if r is None else "rerun" if stale else "passed" if passed else "failed"
    )
    # a moved check has no way or run, nor a plan's from before they were asked: an agent's reads as a command, none said
    agents = c["whose"] == "agent"
    way = WAYS.get(_said(c.get("way")), "command")
    run = c.get("run")
    return {
        "id": c["id"],
        "ask": c.get("ask"),
        "text": c["text"],
        "whose": c["whose"],
        "way": way if agents else None,
        "run": run if agents and isinstance(run, str) and run else None,
        "plain": c.get("plain") is True,
        "state": state,
        "passed": passed,
        "stale": stale,
        "flaky": flaky,
        "changed": False,
        "jobs": None,
        "url": None,
        "by": (makers.get(carried, r["by"]) if carried is not None else r["by"]) if r else None,
        "sha": r.get("sha") if r else None,
        "dirty": r.get("dirty", False) if r else False,
        "files": r.get("files", []) if r else [],
        "carried_from": carried,
        "n": r["n"] if r else None,
        "at": r["at"] if r else None,
        "agent": r.get("agent") if r else None,
        "problem": None,
        "until": None,
    }


def run_file(run: Optional[str]) -> Optional[str]:
    """Return the file a check's run names, from the repo's top, or None when it names none.

    It's a test ID's (tests/test_x.py::test_y) or a bare path's; None for a CI job's name or a command (words with a
    space, or no file extension).
    """

    f = (run or "").partition("::")[0]
    return os.path.normpath(f) if f and not any(ch.isspace() for ch in run or "") and os.path.splitext(f)[1] else None


def _by_commits(check: Check, commits: list[Commit], files: Files) -> None:
    """Fail a check whose test file the task's commits deleted, and mark one whose file they changed.

    It's failed when the last of the thread's own commits (not one brought in) that touched its run's file deleted it,
    and marked changed when one changed it; a commit whose files can't be read says nothing.
    """
    f = run_file(check["run"])
    if f is None:
        return
    said = [got[f] for got in (files(c["sha"]) for c in commits if not c["brought"]) if got and f in got]
    if said and said[-1] == "D" and check["state"] != "closed":
        check["state"], check["passed"], check["stale"] = "failed", False, False  # its last result no longer stands
    check["changed"] = bool(said) and said[-1] != "D"


def _by_ci(check: Check, heads: Heads, url: Optional[str], commits: list[Commit], ancestry: Ancestry) -> None:
    """Set a CI check's result from the jobs on its PR's head commit.

    The head and its jobs are heads' (cistate.read_job_states), matched by the job's name as GitHub reports it.

    Passed or failed, and rerun when the thread's last commit isn't in the head (_current), so the result is older
    than its work; left as it was when git can't tell. A name the head's whole answer doesn't report (ci_jobs) leaves
    the check as it was and lists the names it does (jobs), so the agent can fix its run (its plan's line:
    not_reported). A result keeps its job's page (url), so the Work tab links to it. No PR read: nothing.
    """
    got = heads(url) if url and WAYS.get(_said(check["way"])) == "ci" else None  # the way as its closed set reads
    if got is None or check["state"] == "closed":
        return
    head, jobs, links = got
    word, known = jobs.get(check["run"] or ""), ci_jobs(got, commits, ancestry)
    check["jobs"] = known if word is None else None
    current = _current(head, commits, ancestry)
    if word not in ("passing", "failing") or current is None:
        return
    passed = word == "passing"
    state: kinds.CheckState = "passed" if current and passed else "failed" if current else "rerun"
    check.update({"state": state, "passed": passed, "stale": not current, "flaky": False, "sha": head, "dirty": False})
    check["url"] = links.get(check["run"] or "")
    check.update({"files": [], "by": None, "carried_from": None, "n": None, "at": None, "agent": None})


def _current(head: str, commits: list[Commit], ancestry: Ancestry) -> Optional[bool]:
    """Whether a result on a PR's head counts for the task's work now, or None when git can't tell.

    It does when the thread's last logged commit is the head or in it (ancestry, by ID), so a merge of main or a
    rebase onto it the log never saw still counts. True with no commit logged.
    """
    return True if not commits or commits[-1]["sha"] == head else ancestry(commits[-1]["sha"], head)


def ci_jobs(
    got: Optional[tuple[str, Mapping[str, str], Mapping[str, str]]], commits: list[Commit], ancestry: Ancestry
) -> Optional[list[str]]:
    """List the job names a CI check may use, or None while a later job could still be the one named.

    They're the ones its PR's head reports (got: heads'), when that answer is whole, no job still queued, running or
    waiting to report (UNFINISHED), and is for the thread's current work (_current).

    The record (_by_ci) and save_plan (_check_way) both decide by it, so a name one lets through the other never
    refuses.
    """
    if got is None or _current(got[0], commits, ancestry) is not True:
        return None
    return None if set(got[1].values()) & UNFINISHED else sorted(got[1]) or None


UNFINISHED = frozenset({"running", "waiting"})  # cistate.ci_state's words for a job not yet passed or failed


def not_reported(check: Check) -> Optional[str]:
    """Write the line for a CI check whose job its PR doesn't report, or return None when it needs none.

    The line goes in the check's plan and in save_plan's answer, with the names the PR's head does report, so the
    agent can fix its run.
    """
    return f"Not reported by CI; it reports: {', '.join(check['jobs'])}" if check["jobs"] else None


# each commit's files and what it did to each (git's letter: A, M, D, T), by its ID: a commit never changes
_FILES: dict[str, dict[str, str]] = {}


def _folders(home: str, keys: frozenset[str]) -> list[str]:
    """List the ticked repos of some projects, where a task's commits are asked of git.

    The projects are keys, and the repos are from places.json, as the last build wrote it. None for no project.
    """

    if not keys:
        return []
    try:
        with own.open_text(os.path.join(home, "places.json")) as fh:
            got = json.load(fh)
    except (OSError, ValueError):  # no build yet, or mid-write: no folder to ask
        return []
    repos = got.get("repos") if isinstance(got, dict) else None
    return [
        str(r["path"])
        for r in repos or []
        if isinstance(r, dict) and r.get("company") in keys and r.get("path")
        if flags.is_folder_ticked(str(r["path"]), "chat-tracking")
    ]


# whether one commit is in another, by their IDs: a commit and its history never change
_ANCESTRY: dict[tuple[str, str], bool] = {}


class Outside:
    """What one fold takes from outside its log, and whether that still holds.

    A record is worked out from its log, GitHub's last answer about its PR (heads) and what git says of its commits
    (files, ancestry). One made for each fold (fold_events), which sets the projects whose ticked repos git is asked in
    (_folders). Whoever keeps what a fold gave asks holds() before using it again: the log alone can't say that a job
    in CI finished.

    Each question is asked of git once a fold, and what git can't answer is None: a head that GitHub made and nothing
    fetched yet is in no repo here.
    """

    def __init__(self, home: str) -> None:
        self.home = home
        self.projects: frozenset[str] = frozenset()
        self._told: dict[str, Optional[tuple[str, Mapping[str, str], Mapping[str, str]]]] = {}  # a PR's address -> it
        self._unread: set[tuple[str, ...]] = set()  # the commits no repo answered about
        self._where: Optional[list[str]] = None  # _folders, read once at the first commit asked

    def heads(self, url: str) -> Optional[tuple[str, Mapping[str, str], Mapping[str, str]]]:
        """Return an open PR's head, its jobs and their pages.

        They're as cistate.pr_heads gives them."""
        import cistate  # lazy: start-up

        if url not in self._told:
            self._told[url] = cistate.pr_heads(self.home)(url)
        return self._told[url]

    def files(self, sha: str) -> Optional[Mapping[str, str]]:
        """Return the files a commit changed and what it did to each, or None when no ticked repo has it."""
        if sha not in _FILES:
            tree = ("diff-tree", "--no-commit-id", "--name-status", "-z", "-r", "--root")
            r = self._ask((sha,), tree, (0,))
            if r is None:
                return None
            parts = r.stdout.split("\0")  # each file's letter, then its name: no renames, as -M isn't given
            _FILES[sha] = {os.path.normpath(p): s[:1] for s, p in zip(parts[0::2], parts[1::2]) if s and p}
        return _FILES[sha]

    def ancestry(self, old: str, new: str) -> Optional[bool]:
        """Whether commit old is new or in its history, or None when no ticked repo has both."""
        if (old, new) not in _ANCESTRY:
            r = self._ask((old, new), ("merge-base", "--is-ancestor"), (0, 1))  # 128: a commit this repo hasn't got
            if r is None:
                return None
            _ANCESTRY[(old, new)] = not r.returncode
        return _ANCESTRY[(old, new)]

    def holds(self) -> bool:
        """Whether GitHub's answers a fold took are still its last ones. Never starts git.

        A PR it gives no jobs for now takes nothing back: one that merged leaves the open ones, and its jobs' results
        still stand.
        """
        now = Outside(self.home)
        return all(now.heads(url) in (was, None) for url, was in self._told.items())

    def _ask(
        self, shas: tuple[str, ...], argv: tuple[str, ...], answers: tuple[int, ...]
    ) -> Optional[subprocess.CompletedProcess[str]]:
        """Return git's answer about some commits from the first ticked repo that has them, or None.

        answers: the exit codes that are one.
        """
        if shas in self._unread:
            return None
        if self._where is None:
            self._where = _folders(self.home, self.projects)
        for folder in self._where:
            git = [programpaths.require_program("git"), "-C", folder, *argv, *shas]
            try:
                r = programruns.run_captured(git, "chat-tracking", timeout=3)
            except (OSError, subprocess.SubprocessError):  # git gone, or too slow: unread
                continue
            if r.returncode in answers:
                return r
        self._unread.add(shas)
        return None


def _answered(log: _Lines, e: threadlog.Event) -> bool:
    """Whether an ask is done by a decision, never a commit, and so never planned.

    e is its ask line.

    A question's ask (its thread sized a question, also one sized again after its asks were saved) or a Research one.
    """
    return log.sized.get("work") == "question" or e.get("type") == "Research"


# An ask's state, as _ask sets it:
#     closed    a decision closed it (Not doing, Not a bug). That is final: no later decision opens or answers it,
#               and it stays on the list
#     done      in a fix or a change: a saved plan names it (only in a change that needs one, Record.plan_needed;
#               in any other a plan isn't asked for), it has a commit, and each of its checks that is the
#               agent's has a last result that passed, wasn't dirty and comes after the last commit line that names
#               the ask (so a rebase's copy asks for the run again). With no agent check of its own, the plan and
#               the commit are enough. A Research ask, or any ask of a question, is done by a decision that says
#               Answered and by nothing else. In a thread of only files git ignores it needs no commit, and one
#               agent check at least. Any other ask whose work was live before the task is done by a decision that
#               says Done, until one says Not finished
#     rerun     it would be done but for a result older than its last commit, or dirty
#     progress  a `started` line names it or a commit does; a failed or missing result, or no plan that names it
#               where one is needed, leaves it here. One started and planned whose holding checks have each passed,
#               with no commit yet, lacks only its commit (needs_commit): where the person does git themselves it
#               waits on theirs
#     todo      none of these
#
#   A decision that says Not finished puts an ask not closed or answered back in progress, whatever it has, and holds it
#   there until it's started again. From then it's done by the rules above, but only a commit or PR made or named for it
#   after that start counts, and only a result after it: an older commit stamped again, amended or rebased doesn't.
#
#   A commit counts for an ask its line names (`ask`, `touches`) and for one a decision with no result names it with
#   (one that closes or answers it ties none). Your own and a teammate's checks never hold an ask, nor does a check
#   a decision closed.
def _ask(log: _Lines, i: str, shas: list[str], held: list[Check]) -> Ask:
    """Return one ask, from its last line, with its state as the table above says.

    shas are its commits; held are the checks that hold it. A PR of the thread's own that a decision says did its work
    counts as its commits (Ask.pr).
    """
    e, by, why, pr = log.asks[i], log.closed.get(i), log.changed.get(i), log.by_pr.get(i)
    made, reopened = log.worked(i, shas), i in log.unfinished
    was = log.moved_asks.get(i)
    # a plan names it, or the thread needs none (a moved ask of a thread not sized since included: fold_events's)
    planned = i in log.planned or not log.needs_plan()
    started = i in log.started
    state: kinds.AskState = "progress" if started or made or reopened else "todo"
    answered = _answered(log, e)
    ignored, live = log.sized.get("ignored"), log.answered.get(i)
    passed = all(c["state"] in ("passed", "rerun") for c in held)
    change: Optional[Changed] = {"decision": why["id"], "text": why["text"], "why": why["why"]} if why else None
    if by:
        state = "closed"
    elif answered:
        by = live
        state = "done" if by else state
    elif live and live.get("result") == DONE:
        by, state = live, "done"
    elif ((held and (started or not reopened)) if ignored else made and planned) and passed:
        state = "rerun" if any(c["stale"] for c in held) else "done"
    waits = started and state == "progress" and not (answered or ignored or made) and planned and passed
    closing = by.get("result") if by else None
    out: Ask = {
        "id": i,
        "text": e["text"],
        "plain": e.get("plain") is True,
        "type": e.get("type"),
        "state": state,
        "started": started,
        "made": made,
        "changed": change if state not in ("done", "closed") else None,
        "needs_commit": waits,
        "commits": shas,
        "pr": {"number": pr, "url": log.prs.get(pr), "merged": pr in log.merged} if pr is not None else None,
        "result": closing if closing != "Not finished" else None,  # it closes nothing, so it's never one of these
        "why": by.get("why") if by else None,
        "decision": by.get("id") if by else None,
        "said": by.get("text") if by else None,
        "unfinished": log.unfinished_why.get(i) if state in ("todo", "progress") else None,
        "moved": False,
        "dropped": False,
        "own": bool(was and was.get("own")),
        "until": was.get("until") if was else None,
        "now": None,
        "cause": None,
    }
    if was is not None and i not in log.ordinary:  # as the old list left it: no later line names it yet
        out["state"], out["moved"], out["dropped"] = "done" if was["done"] else "todo", True, bool(was.get("dropped"))
        out["result"], out["why"] = was.get("result"), was.get("why")
        out["now"], out["cause"] = was.get("now"), was.get("cause")
        out["changed"], out["needs_commit"], out["decision"] = None, False, None
    return out


# ---------- what each of the helper's calls refuses ----------

CALLS = ("save_task", "save_plan", "start_ask", "add_decision", "approve_plan")
# a check's, as a refusal says it to the agent that reads it: `you` is the person
WHOSE = {"agent": "the agent's", "you": "the person's", "team": "the team's"}
NO_PLAN = "a question has no plan: answer it with add_decision"
NO_ASKS = "the thread's asks (save_task first)"
# a moved thread's work, which no old list said, until its agent says it (save_task, or save_plan's own `work`)
NO_WORK = f"work: {' or '.join(kinds.PLAN_WORKS)}, as this task's old list didn't say which"
OLD = (
    "this thread was started before the record: it keeps its own files "
    "(work, save_plan, start_ask and add_decision are for a new thread)"
)
IDS = {"R": "an ask", "Q": "a question", "C": "a check", "D": "a decision", "K": "a risk"}  # what each letter names
PLACES = {"asks": "ask", "questions": "question", "checks": "check", "decisions": "decision", "risks": "risk"}
# every field each call takes: its own ("") and those of each record in one of its lists (a plan's `asks`: of each
# ask's part). The helper's schema only names them; a field that isn't here is refused by its name
_TASK = (
    "session task work asks questions did id follows ignored short owner later not_before park until repos route scope "
    "problem success non_goals start before after"
)
PICTURE = ("start", "before", "after")  # the spec's picture: What changes, on the Work tab
SPEC_PARTS = ("problem", "success", "non_goals", *PICTURE)  # save_task's product spec, kept in a `spec` line
_PLAN = "session work asks checks cause approach decisions turned_down risks no_risks cost reuses standards docs decides outcomes"
TAKES: dict[str, dict[str, tuple[str, ...]]] = {
    "save_task": {
        "": tuple(_TASK.split()),
        "asks": ("id", "text", "type"),
        "questions": ("id", "text", "pick", "button", "ask"),
    },
    "save_plan": {
        "": tuple(_PLAN.split()),
        "asks": ("folders", *threadlog.STEP_CODE, *threadlog.STEP_PLAN),
        "checks": ("id", "ask", "text", "whose", "way", "run"),
        "decisions": ("id", "picked", "why"),
        "turned_down": ("way", "why"),
        "risks": ("id", "text", "check", "then"),
        "outcomes": ("when", "then", "kind"),
    },
    "start_ask": {"": ("session", "ask")},
    "add_decision": {"": ("session", "text", "why", *threadlog.DECISION_NAMES, "result")},
    "approve_plan": {"": ("session",)},
}
# what to send for a field a call no longer takes: a plan's per-ask spec parts moved to the task's own spec
# (the checklist is the product spec, the plan the design doc)
_TO_SPEC = "say it in save_task's problem, success, non_goals, before or after"
IN_PLACE = {"todo": "use asks", **dict.fromkeys(("cases", "before", "after", "where", "not_when"), _TO_SPEC)}
# what a plan says of each ask it must cover, by the thread's kind; a Research ask's part, when given, only its
# folders, as before: it's answered, so it changes no file and has no test. Each other ask names what it changes and
# how it's tested (threadlog.STEP_CODE), as an issue form's required fields do (GitHub's issue forms,
# `validations: required: true`), so a reviewer reads the files, names and tests before the code
ASK_NEEDS = {
    "fix": ("folders", *threadlog.STEP_CODE),
    "change": ("folders", *threadlog.STEP_CODE),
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
TASK_TEXTS = ("task", "short", "owner", "follows", "problem", "success", *PICTURE)
TASK_CHARS = {"short": levers.SHORT_NAME_CHARS, "owner": levers.HEADER_CHARS}


def format_refusal(missing: list[str]) -> str:
    """The one line a refused call answers with: each thing missing names, in its order."""
    return f"Not saved: {' '.join('; '.join(missing).split())}."  # one line, whatever a call's words held


def _said(v: object) -> str:
    """A text an agent gave, or nothing for a blank or anything that isn't text."""
    return v.strip() if isinstance(v, str) else ""


def _words(v: object) -> list[str]:
    """Return a list of texts an agent gave, or an empty one when anything in it isn't text with words.

    It's also empty when what the agent gave isn't a list.
    """
    if not isinstance(v, list):
        return []
    said = [x for x in v if isinstance(x, str) and x.strip()]
    return said if len(said) == len(v) else []


def _given(v: object) -> bool:
    return v is not None and v != "" and v != []


def _one_line(v: object) -> bool:
    """Whether a text an agent gave is one line.

    One line is as every reader of the three files splits one (str.splitlines). Anything that isn't text counts as
    one.
    """
    return not isinstance(v, str) or v.splitlines() in ([], [v])


def _breaks(said: Mapping[str, object], of: str = "") -> list[str]:
    """List the refusal of each text in a call that holds a line break.

    Each is named as the call's other refusals name it (`R1's after`, `check 3's text`, `cause`).

    Each text is written as one line of the thread's list, spec or plan, so a second line in one would be read there
    as a line of its own: a step ticked, a Proof, a check passed.
    """
    out: list[str] = []
    for k, v in said.items():
        if isinstance(v, dict):  # a plan's asks, each under its ID
            for i, part in v.items():
                out += _breaks(part, f"{i}'s ") if isinstance(part, dict) else []
            continue
        whole = True
        for n, x in enumerate(v if isinstance(v, list) else [v], 1):
            if isinstance(x, dict):  # a record of a list: by its ID, or its place
                name = x["id"] if _said(x.get("id")) and _one_line(x["id"]) else f"{PLACES.get(k, k)} {n}"
                out += _breaks(x, f"{name}'s ")
            whole = whole and _one_line(x)
        out += [] if whole else [f"{of}{k} has a line break"]
    return out


def _one_of(words: tuple[str, ...]) -> str:
    return " or ".join(filter(None, (", ".join(words[:-1]), words[-1])))


def _extra(call: str, level: str, name: str, item: Mapping[str, object]) -> list[str]:
    """List the refusal of each field a call doesn't take, by its name.

    So nothing passes here and is refused when its line is written.

    Name: whose field it is (`the call`, `R1`, `check 2`).
    """
    more = [k for k in item if k not in TAKES[call][level]]
    return [f"{name} has {k}, which {call} doesn't take" + (f": {IN_PLACE[k]}" if k in IN_PLACE else "") for k in more]


def _unknown(sent: object, have: Iterable[str], letter: str, of: str = "", its: str = "") -> list[str]:
    """Refuse an ID Shabash never gave for that kind of thing, or return nothing for one it did.

    An agent never makes one up.

    Another thing's ID by what it isn't (`C1 isn't an ask`), any other as not in the log. its: whose ID it is (`check
    2's `), said for one that isn't a text, which has no words of its own to be named by.
    """
    if isinstance(sent, str) and sent in have:
        return []
    if any(x != letter and threadlog.parse_number(sent, x) is not None for x in IDS):
        return [f"{of}{sent} isn't {IDS[letter]}"]
    return [f"{of}{_said(sent) or its + 'ID'} isn't in the log"]


def _named(
    call: str, args: Mapping[str, object], field: str, letter: str, have: Iterable[str], out: list[str]
) -> list[tuple[str, Mapping[str, object]]]:
    """Return each record in one of a call's lists with the name a refusal gives it.

    That's its ID when it sends one the log has, else its place (`check 2`).

    Refused: a list that isn't one, an ID the log doesn't have or one sent twice, and a field the call doesn't take.
    One that isn't a record reads as an empty one, so it's named for all it lacks.
    """
    v = args.get(field)
    if not isinstance(v, list):
        out += [f"{field} isn't a list"] if _given(v) else []
        return []
    have, seen, named = set(have), set[str](), []
    for i, x in enumerate(v, 1):
        item: Mapping[str, object] = x if isinstance(x, dict) else {}
        name, sent = f"{PLACES.get(field, field)} {i}", item.get("id")
        if letter and _given(sent):
            out += _unknown(sent, have, letter, its=f"{name}'s ") or (
                [f"{sent} is given twice"] if sent in seen else []
            )
            if isinstance(sent, str) and sent in have:
                name = sent
                seen.add(sent)
        out += _extra(call, field, name, item)
        named.append((name, item))
    return named


# code in a line a person reads (standards/docs.md's copy brief): a backtick, a path or a file's name. A path is a
# word with a / that ends in a file's ending (`tools/stage.py`) or has two (`web/app/page`), so `and/or`, `5/5` and
# `shaba.sh/security` are words; a file's name counts only when the thread's repo has that file (Facts' `file`), so
# `Next.js` and `shaba.sh` are words too. A check's `run` is where code goes, and is never read for it
TICKS = re.compile(r"`[^`]*`?")  # a backtick's span, to its closing one or the line's end
EDGES = "()[]{}<>,;:!?\"'"  # what may stand around a file's name in a line: `(lift.swift + plantdeck.py)`
# an agent's check's way as given, read only when it's one of them (kinds.CHECK_WAYS)
WAYS: dict[str, kinds.CheckWay] = {w: w for w in kinds.CHECK_WAYS}


def _path(word: str, folder: Callable[[str], bool]) -> bool:
    """Whether a word of a line is a file or folder path.

    It is when it starts at a folder (`./`, `~/`, `/`), or when its parts between slashes, none empty (a web address
    has `//`), end in a file's ending that starts with a letter (`stage.py`, never `2.5`) or start at a folder the
    repo has (`web/app`), so `read/write/delete` and `12/3/2026` are words.

    Folder: whether the thread's repo has a folder of that name at its top.
    """
    w = word.strip(EDGES).rstrip(".")
    parts = w.split("/")
    if len(parts) < 2:
        return False
    if w.startswith(("./", "~/", "/")):
        return bool(parts[-1])
    end = parts[-1].rpartition(".")
    return all(parts) and ((bool(end[0]) and end[2][:1].isalpha()) or folder(parts[0]))


JOINERS = ("+", "&", "and", "/", "")  # a word that only joins two others, left with nothing after it once code is out


def _plain_words(name: str, text: str, how: str, facts: Facts) -> list[str]:
    """Refuse a line people read when it holds code, and offer the line without it.

    The refusal says the rule, and the line offered ends on no joiner left without its other half (`Plant tools`,
    never `Plant tools +`).

    How: where the code goes instead, said after the rule. facts: the files and folders the thread's repo has.
    """
    words = TICKS.sub("", text).split()
    paths = [w for w in words if _path(w, facts["folder"])]
    named = [w for w in words if "." in w.strip(EDGES + ".") and w not in paths and facts["file"](w.strip(EDGES + "."))]
    marks = [m for m, hit in (("a backtick", "`" in text), ("a path", paths), ("a file name", named)) if hit]
    if not marks:
        return []
    kept = [w for w in words if w not in paths and w not in named]  # each code's word
    left = re.sub(r"\(\s*\)", "", " ".join(kept)).split()
    while left and left[-1].strip(EDGES + "-") in JOINERS:
        left.pop()
    bare = " ".join(left).strip(" ,;:-")
    fix = f', as "{bare}"' if bare else ""
    return [f"{name} holds {_one_of(tuple(marks))}: write what a person sees, with no code or file names{fix}{how}"]


def _names_plain(
    args: Mapping[str, object], record: Record, asks: list[tuple[str, Mapping[str, object]]], facts: Facts
) -> list[str]:
    """Refuse code in a task's name, its short name and its asks' texts, when they're new or changed.

    save_task's name and short name are each refused (_plain_words) only when it renames the thread, and each ask's
    text it sends when the ask is new or its saved words were read (plain).

    A saved ask sent by its ID alone is kept as it is, and one saved before these rules (a thread from before sending
    its asks again) is never read.
    """
    out: list[str] = []
    for f, was in (("task", record["title"]), ("short", record["short"])):
        if _said(args.get(f)) != (was or ""):
            out += _plain_words(f, _said(args.get(f)), "", facts)
    unread = {a["id"] for a in record["asks"] if not a["plain"]}
    for name, a in asks:
        if "text" in a and str(a.get("id")) not in unread:
            out += _plain_words(f"{name}'s text", _said(a.get("text")), "", facts)
    return out


def _lacks(name: str, item: Mapping[str, object], fields: tuple[str, ...]) -> list[str]:
    return [f"{name} has no {f}" for f in fields if not _said(item.get(f))]


def _plain(folder: str, name: bool = False) -> bool:
    """Whether a folder an agent named is a plain path a repo can hold.

    Relative, with no `..` part, no leading `-` and none of git's pattern marks. name: one folder's name, with no `/`
    and not `.`.
    """
    parts = folder.split("/")
    off = folder.startswith(("/", "-")) or ".." in parts or any(c in folder for c in "*?[")
    return not off and not (name and (len(parts) > 1 or folder == "." or "\\" in folder))


def _task_fields(args: Mapping[str, object]) -> list[str]:
    """List what's wrong with a saved task's own fields, besides its asks and questions.

    They're save_task's: each must be of the type its line takes, the names no longer than the list's readers take
    (checklist's header lines).
    """
    out = [] if _said(args.get("task")) else ["task"]
    out += [f"{f} isn't text" for f in TASK_TEXTS[1:] if _given(args.get(f)) and not isinstance(args.get(f), str)]
    for f, most in TASK_CHARS.items():
        if len(_said(args.get(f))) > most:
            out.append(f"{f} is {len(_said(args.get(f)))} characters, {most} at most")
    repos = args.get("repos")
    if _given(repos) and not all(_plain(r, True) for r in _words(repos) or [".."]):
        out.append("repos isn't a list of plain folder names")
    if args.get("ignored") is not None and not isinstance(args.get("ignored"), bool):
        out.append("ignored isn't true or false")
    return out


def _boxed(name: str, text: object) -> str:
    """The refusal of a picture's box that's too long to draw, or "" for one that fits.

    Too long is past levers.PICTURE_WORDS_MAX words; a box not given fits."""
    n = len(_said(text).split()) if isinstance(text, str) else 0
    return f"{name} is {n} words, {levers.PICTURE_WORDS_MAX} at most: one box" if n > levers.PICTURE_WORDS_MAX else ""


def _spec_plain(args: Mapping[str, object], facts: Facts) -> list[str]:
    """Return what's wrong with a product spec's words, if anything.

    Its problem and success are each one line of a person's words, and its non_goals a list of them, none holding
    code (_plain_words), since the drawer shows them as written."""
    out: list[str] = []
    for f in ("problem", "success", *PICTURE):
        if isinstance(args.get(f), str) and _said(args.get(f)):
            out += _plain_words(f, _said(args.get(f)), "", facts)
    out += [_boxed(f, args.get(f)) for f in PICTURE if _boxed(f, args.get(f))]
    goals = args.get("non_goals")
    if _given(goals) and (not isinstance(goals, list) or not all(isinstance(g, str) for g in goals)):
        return [*out, "non_goals isn't a list of words"]
    for i, g in enumerate(_words(goals)):
        out += _plain_words(f"non_goals {i + 1}", g, "", facts)
    return out


def _unpictured(args: Mapping[str, object], record: Record) -> list[str]:
    """The refusal of a fix or change sized without its before and after.

    Empty for one that has both or isn't a fix or change. It's asked only as the thread is first sized, so a thread sized before pictures were asked never is."""
    sizing = not record["work"] and args.get("work") in ("fix", "change")
    spec = record["spec"]
    has = (_said(args.get("before")) or spec["before"]) and (_said(args.get("after")) or spec["after"])
    if sizing and not has:
        return ["before and after: what happens now and once it's done, a few words each"]
    return []


def _button(name: str, question: Mapping[str, object]) -> list[str]:
    """Return why a question's button can't be drawn: more words than a button holds, or none.

    A question with no button gives nothing."""
    words = len(_said(question.get("button")).split())
    if not _given(question.get("button")) or 0 < words <= levers.BUTTON_WORDS_MAX:
        return []
    return [f"{name}'s button is {words} words, 1 to {levers.BUTTON_WORDS_MAX}: the verb it does (Appeal)"]


def _task(args: Mapping[str, object], record: Record, facts: Facts, out: list[str]) -> None:
    """Add what keeps a task from being saved.

    A `work` that isn't one of the three, or another once a plan is saved or an ask has a commit; no asks, more open
    after the call than levers.ASKS_MAX or more ever than levers.ASKS_EVER_MAX; an ask with no text (a saved one sent
    by its ID alone is kept), too many words (levers.ASK_WORDS_MAX) or a type that isn't a step's kind (Research
    alone, for a question), or whose words start as a person's step (threadlog.is_persons_step); a question with no
    question mark or no pick; no `task`; a name of the wrong type or longer than its readers take, `repos` that aren't
    plain folder names. An ask's text, or a `task` or `short` that renames the thread, that holds code (_plain_words: a
    backtick, a path, a file the repo has).
    """
    work, known = args.get("work"), [a["id"] for a in record["asks"]]
    out += _extra("save_task", "", "the call", args)
    if work not in kinds.THREAD_WORKS:
        out.append(f"work isn't {_one_of(kinds.THREAD_WORKS)}")
    elif record["work"] and work != record["work"]:  # what makes an ask done can't change under work already planned
        held = (
            ["its plan is saved"]
            if record["plan"]
            else [f"{a['id']} has a commit" for a in record["asks"] if a["commits"]]
        )
        out += [f"work stays {record['work']}: {why}" for why in held[:1]]
    asks = _named("save_task", args, "asks", "R", known, out)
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
            out += [f"{name}'s type isn't {_one_of(types)}"] if "type" in a and a.get("type") not in types else []
            continue
        out += _lacks(name, a, ("text",))
        if len(_said(a.get("text")).split()) > levers.ASK_WORDS_MAX:
            out.append(f"{name} is {len(_said(a.get('text')).split())} words, {levers.ASK_WORDS_MAX} at most")
        if a.get("type") not in types:
            out.append(f"{name}'s type isn't {_one_of(types)}")
        if threadlog.is_persons_step(_said(a.get("text"))):  # the list would read it as the person's step
            out.append(f"{name} starts You:, which is a question for the person: send it in questions")
        if threadlog.is_tried_step(
            _said(a.get("text"))
        ):  # its step, ticked, would read as a tried check (checklist_text.TEST_BOX)
            out.append(
                f"{name} starts as a check's result (Test passed:), which its step would read as: word it as the ask"
            )
    for name, q in _named("save_task", args, "questions", "Q", [q["id"] for q in record["questions"]], out):
        if "?" not in _said(q.get("text")):
            out.append(f"{name} has no question mark")
        out += _lacks(name, q, ("pick",))
        out += _button(name, q)
        if _given(q.get("ask")):
            out += _unknown(q.get("ask"), known, "R", f"{name}'s ask ")
    out += _task_fields(args) + _breaks(args)


def _plan_ask(rid: str, said: object, needs: tuple[str, ...], facts: Facts, out: list[str]) -> bool:
    """Check one ask of a plan, adding what it lacks to the refusals; return whether it lacks its code.

    Each part its thread's kind needs, and each it gives, readable, the missing ones said in one line (`R1 has no
    files, names or tests`); its folders and files plain paths (_plain) that lie in the repo. A file may be one the
    ask adds, so it's never looked for.
    """
    part: Mapping[str, object] = said if isinstance(said, dict) else {}
    out += _extra("save_plan", "asks", rid, part)
    lacks = tuple(
        f for f in ("folders", *threadlog.STEP_CODE) if not _words(part.get(f)) and (f in needs or _given(part.get(f)))
    )
    out += [f"{rid} has no {_one_of(lacks)}"] if lacks else []
    for kind, f in [(k[:-1], f) for k in ("folders", "files") for f in _words(part.get(k))]:
        if not _plain(f):
            out.append(f"{rid}'s {kind} {f} isn't a relative path with no .., *, ?, [ or leading -")
        elif facts["repos"] and f.split("/")[0] not in facts["repos"]:
            out.append(f"{rid}'s {kind} {f} needs its repo first: {facts['repos'][0]}/{f}")
        elif not facts["in_repo"](f):
            out.append(f"{rid}'s {kind} {f} isn't inside the repo")
    out += _step_plan(rid, part, facts)
    return any(f in threadlog.STEP_CODE for f in lacks)  # only they are new, and shown by STEP_EXAMPLE


def _step_plan(rid: str, part: Mapping[str, object], facts: Facts) -> list[str]:
    """Return what's wrong with an ask's own plan, as lines to fix.

    Each part of threadlog.STEP_PLAN may be left out: its parts a list of short names (a picture's box each, _boxed),
    and how, picked and turned_down each one line of at most levers.STEP_PLAN_WORDS_MAX words; none holding code
    (_plain_words), since its step shows them as written."""
    out: list[str] = []
    parts = part.get("parts")
    if _given(parts) and not _words(parts):
        out.append(f"{rid}'s parts isn't a list of names")
    for i, name in enumerate(_words(parts)):
        out += [b for b in (_boxed(f"{rid}'s part {i + 1}", name),) if b]
        out += _plain_words(f"{rid}'s part {i + 1}", name, "", facts)
    for f in threadlog.STEP_PLAN[1:]:
        v = part.get(f)
        if not _given(v):
            continue
        if not isinstance(v, str) or not _one_line(v):
            out.append(f"{rid}'s {f} isn't one line of text")
            continue
        n = len(v.split())
        if n > levers.STEP_PLAN_WORDS_MAX:
            out.append(f"{rid}'s {f} is {n} words, {levers.STEP_PLAN_WORDS_MAX} at most: one line")
        out += _plain_words(f"{rid}'s {f}", v, ", and put the code in the commit", facts)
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
    return out + _plain_words(f"{name}'s text", text, ", and put the test or command in run", facts)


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
            [f"{name} is {WHOSE[str(whose)]}: way and run are for the agent's checks"]
            if _given(way) or _given(run)
            else []
        )
    if _given(way) and way not in kinds.CHECK_WAYS:
        return [f"{name}'s way isn't {_one_of(kinds.CHECK_WAYS)}"]
    if _given(run) and not isinstance(run, str):
        return [f"{name}'s run isn't text"]
    if (new or _given(way) or _given(run)) and not (_given(way) and _said(run)):
        return [
            f"{name} needs way and run: way {_one_of(kinds.CHECK_WAYS)}, and run the test's ID, the CI job's name or "
            f"the command, {RUN_EXAMPLE}"
        ]
    refused = jobs and WAYS.get(_said(way)) == "ci" and _said(run) not in jobs
    return [f"{name}'s run isn't a job its PR's CI reports: {', '.join(jobs or [])}"] if refused else []


def _plan_checks(
    checks: list[tuple[str, Mapping[str, object]]], record: Record, facts: Facts, out: list[str]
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
        out += [] if was and "text" not in c else _lacks(name, c, ("text",))  # by its ID alone: kept as it is
        if kinds.PROBLEM.strip() in _said(c.get("text")):  # a failed Test line is split there (listchecks.tests_in)
            out.append(f"{name}'s text can't hold '{kinds.PROBLEM}'")
        if _said(c.get("text")) and (not was or was["plain"]):  # one saved before these rules is never read
            out += _check_words(name, _said(c.get("text")), facts)
        if was:
            if any(
                _given(got) and got != its for got, its in ((c.get("ask"), was["ask"]), (c.get("whose"), was["whose"]))
            ):
                out.append(f"{name} stays {was['ask']}'s and {WHOSE[was['whose']]}: add a new check instead")
            out += _check_way(name, c, was["whose"], new=False, jobs=record["ci_jobs"])
            continue
        out += _unknown(c.get("ask"), known, "R", f"{name}'s ask ")
        if c.get("whose") not in kinds.CHECK_WHOSE:
            out.append(f"{name}'s whose isn't {_one_of(kinds.CHECK_WHOSE)}")
        else:
            out += _check_way(name, c, c.get("whose"), new=True, jobs=record["ci_jobs"])
        said = (c.get("ask"), c.get("whose"), _said(c.get("text")))
        same = [k["id"] for k in record["checks"] if (k["ask"], k["whose"], k["text"]) == said]
        out += [f"{same[0]} already says this: send its id to reword it"] if same else []
        held.setdefault(_said(c.get("ask")), []).append(c.get("whose"))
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
    named = _words(args.get("standards"))
    wrong = [s for s in named if not facts["standard"](s)]
    if wrong:  # the ids it has, whose titles save_task's answer gave
        has = ", ".join(facts["rules"]())
        out += [f"standard {s} isn't in {facts['guide']} (it has: {has})" for s in wrong]
    if len(named) > levers.PLAN_STANDARDS_MAX:
        out.append(f"standards: at most {levers.PLAN_STANDARDS_MAX}, the ones this change most needs, best first")
    unknown = [s for s in _words(args.get("docs")) if not facts["doc"](s)]
    if unknown:
        have = facts["sections"]()
        words = (  # what tells two READMEs apart
            "each one's words are in `~/.shabash/checklists/_docs/<section>.md`, and the path of the file they're from in "
            "`~/.shabash/checklists/_docs/<the part before its first slash>.json`"
        )
        there = f"they have: {', '.join(have)}; {words}" if have else "the repo has none Shabash reads: leave docs out"
        out += [f"section {s} isn't in the repo's docs ({there})" for s in unknown]
    return out


def _plan(args: Mapping[str, object], record: Record, facts: Facts, out: list[str]) -> None:
    """Add what keeps a plan from being saved.

    A question's thread. An ask the plan must cover (not closed, not Research) left out, without the parts its kind
    needs (ASK_NEEDS: its folders, and the files, names and tests it changes and is checked by, with one example after
    the asks), or with no check that no decision closed, counting the saved checks the call leaves out, which
    stay; in a thread of only files git ignores, with none of those the agent's. A folder or file that isn't a plain
    path (_plain) inside the repo, or, in a chat started in a folder of repos, doesn't start with one of the thread's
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
    if had is not None and _given(said) and said != had:
        out.append(f"work is {had}: leave it out, or change it with save_task")
        return
    work = had or next((w for w in kinds.PLAN_WORKS if w == said), None)
    if work != "fix" and work != "change":
        wrong = f"work isn't {_one_of(kinds.PLAN_WORKS)}" if _given(said) else NO_WORK
        out.append(NO_PLAN if (work or said) == "question" else wrong)
        return
    out += _extra("save_plan", "", "the call", args)
    said, known = args.get("asks"), [a["id"] for a in record["asks"]]
    parts: Mapping[object, object] = said if isinstance(said, dict) else {}
    for rid in parts:
        out += _unknown(rid, known, "R")
    notes: list[str] = []  # what its checks lack, said after its asks
    checks = _named("save_plan", args, "checks", "C", record["ids"]["C"], notes)
    held, checked = _plan_checks(checks, record, facts, notes)
    lacking = False  # an ask lacks one of the parts its kind needs: the example is said once, after the asks
    for a in record["asks"]:
        rid, research = a["id"], a["type"] == "Research"  # a Research ask is answered: no part, no check
        must = a["state"] != "closed" and not research
        if rid in parts:
            lacking = _plan_ask(rid, parts[rid], ASK_NEEDS["research" if research else work], facts, out) or lacking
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
    out += _breaks(args)


def _plan_parts(args: Mapping[str, object], record: Record, work: str, out: list[str]) -> None:
    """A plan's own parts: those its thread's kind needs, and each it gives, whole."""
    for field in (*PLAN_TEXTS, *PLAN_LISTS):
        v = args.get(field)
        if not (_said(v) if field in PLAN_TEXTS else _words(v)) and (field in PLAN_NEEDS[work] or _given(v)):
            out.append(field)
    made = [d["id"] for d in record["decisions"]]  # add_decision's lines: a plan's decision never takes one's ID
    decisions = _named("save_plan", args, "decisions", "D", record["ids"]["D"], out)
    for name, d in decisions:
        out += [f"{name} is a decision already made: leave its ID out for a new one"] if name in made else []
        out += _lacks(name, d, ("picked", "why"))
    turned = _named("save_plan", args, "turned_down", "", (), out)
    for name, t in turned:
        out += _lacks(name, t, ("way", "why"))
    risks = _named("save_plan", args, "risks", "K", record["ids"]["K"], out)
    out += [_boxed("decides", args.get("decides"))] if _boxed("decides", args.get("decides")) else []
    outcomes = _named("save_plan", args, "outcomes", "", (), out)
    for name, o in outcomes:
        out += _lacks(name, o, ("when", "then"))
        out += [] if o.get("kind") in kinds.OUTCOME_KINDS else [f"{name}'s kind isn't {_one_of(kinds.OUTCOME_KINDS)}"]
        out += [b for f in ("when", "then") if (b := _boxed(f"{name}'s {f}", o.get(f)))]
    if len(outcomes) < 2 and ("decides" in PLAN_NEEDS[work] or outcomes or _said(args.get("decides"))):
        out.append("outcomes: where each answer to decides ends, two at least")
    if outcomes and not _said(args.get("decides")) and "decides" not in PLAN_NEEDS[work]:
        out.append("decides")  # outcomes answer it, so they never come without it
    for name, k in risks:
        out += _lacks(name, k, ("text",))
        out += [b] if (b := _boxed(f"{name}'s then", k.get("then"))) else []
        if _given(k.get("check")):  # a saved check, by its ID: a new one has none to name yet
            out += _unknown(k.get("check"), record["ids"]["C"], "C", f"{name}'s check ")
    if work == "change":
        out += [] if decisions else ["a decision picked, with its why"]
        out += [] if turned else ["a way turned down, with its why"]
        out += [] if risks or _said(args.get("no_risks")) else ["risks, or no_risks with its reason"]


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
    out += _extra("start_ask", "", "the call", args)
    if ask is None:
        out += _unknown(rid, (), "R") if _said(rid) else ["ask"]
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


def _approve(args: Mapping[str, object], record: Record, facts: Facts, out: list[str]) -> None:
    """Add what keeps the thread's last plan from being approved.

    No saved plan, one approved already, or no message of the person's since it was saved (facts' said_at, compared
    as times: Claude Code's are UTC, the log's local), so an agent can't approve a plan in the turn that saved it. The
    log keeps whole seconds, so a message counts only from the second after the plan's: one sent in the same second
    could be from before it, and is asked again. A time that doesn't read as one is refused too, saying which: with no
    order to tell, a yes can't be shown to come after the plan."""
    out += _extra("approve_plan", "", "the call", args)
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

    The address is the PR's own page, as threadlog.PR_ADDRESS reads it: its owner/name and number, in any repo."""
    url = got.strip() if isinstance(got, str) else ""
    m = threadlog.PR_ADDRESS.match(url)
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
    if had is not None and not threadlog.same_pr(had, url, ghrepo.names_now(base.data_home())):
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
        if _given(args.get("result")):
            out.append(
                f"result: a decision that names a {'commit' if k == 'commit' else 'PR'} closes nothing, so leave result out"
            )
    shas = {c["sha"]: c["brought"] for c in record["commits"]}
    have = {"ask": ("R", record["ids"]["R"]), "check": ("C", record["ids"]["C"]), "question": ("Q", record["ids"]["Q"])}
    for k in about:
        if k in have:
            out += _unknown(args.get(k), have[k][1], have[k][0], its=f"the {k}'s ")
        elif k == "pr":
            out += [x for x in (_pr_named(args.get(k), record, facts),) if x]
        elif args.get(k) not in shas:
            if not _said(args.get(k)):
                out.append("commit ID isn't in the thread's commits")
            elif facts["claim"]():
                out.append(f"commit {_said(args.get(k))} isn't in the thread's commits" + _found(facts))
        elif shas[str(args.get(k))]:
            out.append(
                f"{args.get(k)} was brought in, not made for an ask: name the commit it brought, or its PR's link as `pr`"
            )
    return out


def _said_done(args: Mapping[str, object], record: Record, answered: set[str]) -> list[str]:
    """Return why a decision can't say Done: it's for an ask whose work was live before the task.

    Refused for a check (its run says), an ask that's answered, one with a commit or PR of its own here (they and its
    checks finish it), and one with an agent's check that hasn't passed. answered: the asks done by their answer."""
    if _given(args.get("check")):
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
    about = [k for k in threadlog.DECISION_NAMES if _given(args.get(k))]
    out += _extra("add_decision", "", "the call", args)
    if not _said(args.get("text")):
        out.append("text (your answer)" if "question" in about else "text")
    if not _said(args.get("why")):
        out.append("why")
    out += _decision_names(args, about, record, facts)
    answered = {a["id"] for a in record["asks"] if a["type"] == "Research" or record["work"] == "question"}
    if args.get("ask") in answered and ("commit" in about or "pr" in about):  # done by its answer alone (_answered)
        out.append(f"{args.get('ask')} is answered, never done by a commit or PR: give result Answered instead")
    reopens = args.get("result") == NOT_FINISHED
    ended = {
        a["id"]: ("answered" if a["result"] == "Answered" else "closed", a["decision"])
        for a in record["asks"]
        if not (reopens and a["result"] == DONE)
    }
    ended.update({d["check"]: ("closed", d["id"]) for d in record["decisions"] if d.get("check") and d.get("result")})
    for i in (_said(args.get("ask")), _said(args.get("check"))):
        how, by = ended.get(i, ("", None))
        out += [f"{i} is {how} by {by}"] if by else []
    if args.get("result") == "Answered":  # only a question's ask or a Research one is answered, and never a check
        asked = [a["id"] for a in record["asks"] if a["id"] not in answered]
        for i in (i for i in (*asked, *record["ids"]["C"]) if i in (args.get("ask"), args.get("check"))):
            done = (
                ""
                if i.startswith("C")
                else ". Done already? Name its `commit` or `pr` in place of result, or give Done when it was live before this task"
            )
            out.append(f"{i} isn't a question: close it with Not doing or Not a bug, or leave result out{done}")
    if args.get("result") == DONE:
        out += _said_done(args, record, answered)
    if reopens and "check" in about:
        out.append("Not finished is said of an ask: name the ask in place of the check")
    if _given(args.get("result")):
        if args.get("result") not in kinds.DECISION_RESULTS:
            out.append(f"result isn't {_one_of(kinds.DECISION_RESULTS)}")
        if "ask" not in about and "check" not in about:
            out.append("the ask or check the result closes")
    out += _breaks(args)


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
    (_breaks). What each call refuses besides is in its checker's docstring: _task, _plan, _start, _decision and _approve.
    """
    if call not in CALLS:
        raise ValueError("not one of the helper's calls")
    asked = any(args.get(f) is not None for f in ("asks", "questions"))  # what only a typed thread takes
    if call == "save_task" and args.get("work") is None and not asked and not record["typed"]:
        return []  # a thread made the old way: nothing here is asked of it
    if facts["old"]:
        return [OLD]
    if call != "save_task" and not record["typed"]:
        return [NO_ASKS]
    out: list[str] = []
    if call == "save_task":
        _task(args, record, facts, out)
    elif call == "save_plan":
        _plan(args, record, facts, out)
    elif call == "start_ask":
        _start(args, record, out)
    elif call == "approve_plan":
        _approve(args, record, facts, out)
    else:
        _decision(args, record, facts, out)
    return out
