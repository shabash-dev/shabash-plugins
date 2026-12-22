"""Gather what a task's log lines made, by ID, in one pass in the order they stand.

threadrecord.fold_events works the task's record out from what's gathered here.
"""

from __future__ import annotations

import logshapes

TYPE_CHECKING = False  # true only for a type checker: the imports below are for hints, and typing isn't loaded
if TYPE_CHECKING:
    from typing import Iterable, Mapping
    import records_task
    from records_carried import ReviewComment


NOT_FINISHED = "Not finished"  # a decision's result that opens an ask again (TaskLines.unfinished)
NOT_DONE = ("Not doing", "Not a bug")  # a decision's result that closes an ask; Answered finishes a question's
DONE = "Done"  # a decision's result for an ask whose work was live before the task: done, with no commit of its own


def commit_of(e: logshapes.Event, original: dict[str, str], taken: set[str]) -> tuple[str, bool]:
    """Say which of a task's commits a line is about, and whether the line brings it back.

    The line is a `commit` one, read by what a commit's stamp means: -> (the sha that commit was first stamped under
    in this log, whether this line brings back one that had left).

    The one rule for a thread's commits, which threadrecord.fold_events follows. Kept across a log's lines:
    original, each copy's first original, and taken, the commits that left.

    A line stamps its sha for this thread. With copy_of, a rebase replaced that commit with this one: the same commit
    under a new ID, whether or not the log has the original's own line (a line left out, or a stamp from before the
    log), so a copy of one never stamped here is this thread's commit, under the copy's ID. With taken, the commit
    was stamped again for another thread and left this one, under whichever of its IDs the line names. Any later
    line for it that isn't taken (a stamp again, a copy: rewrites stamps a copy only for the thread whose stamp is
    in force) says it is this thread's again.
    """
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


def sort_by_id(ids: Iterable[str]) -> list[str]:
    return sorted(ids, key=lambda i: logshapes.parse_number(i, i[:1]) or 0)


class _Commits:
    """The commits a task's log names, each with the asks it counts for.

    They're fold_events's, by the sha first stamped (commit_of), and
    each ask has the place in the log of the line that last changed it.

    A rebase's copy (copy_of) is a change to every ask its original names, and so is a commit that left for another
    thread coming back. One stamped again as it was changes nothing but the asks it newly names: the same commit holds
    the same files. A decision that names a commit with an ask (decide) makes the commit count for that ask, from the
    line that last changed it.
    """

    def __init__(self) -> None:
        self.kept: dict[str, records_task.Commit] = {}
        self.asks: dict[str, dict[str, int]] = {}
        self.placed: dict[str, int] = {}  # the place of the line that last changed each commit: its stamp, a copy's
        self.original: dict[str, str] = {}
        self.taken: set[str] = set()
        self.decided: set[str] = set()  # the commits a decision names
        # the place each commit was first stamped at, when it was made here: not a merge, a carried commit or a copy
        self.born: dict[str, int] = {}
        self.claimed: dict[tuple[str, str], int] = {}  # the place of the last decision naming each commit and ask

    def take(self, e: logshapes.Event, place: int) -> None:
        first, back = commit_of(e, self.original, self.taken)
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
        c["touches"] = sort_by_id({*c["touches"], *e.get("touches", [])})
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

    def now(
        self, given: Mapping[str, object]
    ) -> tuple[list[records_task.Commit], dict[str, list[tuple[int, str]]], list[records_task.Commit]]:
        """Return the task's commits now, those of each ask, and those nobody has decided on.

        They're (the thread's commits; for each ask of given, the asks the log gave, (the place of the line that last
        changed it, the sha) of each of its commits; those commits that are undecided, as Record says).
        """
        out: list[records_task.Commit] = []
        by_ask: dict[str, list[tuple[int, str]]] = {}
        undecided: list[records_task.Commit] = []
        for first, c in self.kept.items():
            if first not in self.taken:
                mine = {a: at for a, at in self.asks[first].items() if a in given}
                out.append({**c, "asks": sort_by_id(mine)})
                for a, at in mine.items():
                    by_ask.setdefault(a, []).append((at, c["sha"]))
                if not c["brought"] and (c["outside"] or not mine) and first not in self.decided:
                    undecided.append(out[-1])
        return out, by_ask, undecided


class TaskLines:
    """Everything a task's log lines made, by ID, gathered in one pass.

    The pass is fold_events's.

    Place counts the lines as they're folded: the one order anything here is compared by (a line's own `n` can repeat
    or run backwards in a log put together wrong).
    """

    def __init__(self) -> None:
        self.place = 0
        self.title: str | None = None
        self.short: str | None = None
        self.spec: records_task.Spec = {
            "problem": "",
            "success": "",
            "non_goals": [],
            "start": "",
            "before": "",
            "after": "",
        }
        self.sized: logshapes.Event = {}  # every `sized` line's fields, each as last given
        self.asks: dict[str, logshapes.Event] = {}  # each ask's last `ask` line
        self.questions: dict[str, records_task.Question] = {}
        self.checks: dict[str, logshapes.PlanCheck] = {}  # every check a plan saved
        self.planned: set[str] = set()  # the asks a saved plan names
        self.results: dict[str, list[tuple[int, logshapes.Event]]] = {}  # each check's results that stand, with places
        self.makers: dict[int, str] = {}  # who made each result, by its line's `n`: a carried one's maker is its run's
        self.closed: dict[str, logshapes.Event] = {}  # the first decision that closed each ask or check: it's final
        self.answered: dict[str, logshapes.Event] = {}  # the first decision that says Answered or Done, by its ask
        self.decisions: list[logshapes.Event] = []
        self.started: set[str] = set()
        # each ask whose last word was Not finished, with the place it was started again at, None until it is: only
        # work after that place finishes it
        self.unfinished: dict[str, int | None] = {}
        self.unfinished_why: dict[str, str] = {}  # and that word's why
        self.changed: dict[str, logshapes.Event] = {}  # the last decision with no result that names each ask
        self.ids: set[str] = set()  # every ID a line gave
        self.plan: logshapes.Event | None = None
        self.plans: list[int] = []
        self.approved: int | None = None
        self.yes_words = ""
        # each reader's `reading` line, by its agent's ID and the plan it read: a reader resumed for a later plan is
        # a second start
        self.reading: dict[tuple[str, int], logshapes.Event] = {}
        self.reads: list[logshapes.Event] = []
        self.grown = False  # a `grown` line: the change passed levers.PLAN_LINES with asks no plan had
        self.commits = _Commits()
        # a moved thread's last `moved` line, its asks and checks by ID, the moved asks a later line has named (each
        # by the ordinary rules from then), and its follow-ups taken up, by their places
        self.moved: logshapes.Moved | None = None
        self.moved_asks: dict[str, logshapes.MovedAsk] = {}
        self.moved_checks: dict[str, logshapes.MovedCheck] = {}
        self.ordinary: set[str] = set()
        self.taken: dict[int, logshapes.Event] = {}
        self.lines_decided: set[int] = set()  # the places of its steps taken off that a decision names
        self.merged_in: int | None = None
        self.pr_url: str | None = None
        self.merged: set[int] = set()  # the PRs a `pr` line says merged
        self.prs: dict[int, str | None] = {}  # each PR a `pr` line names, its address the first line's that had one
        self.by_pr: dict[str, int] = {}  # the PR the last decision naming each ask with a PR says did its work
        self.by_pr_at: dict[str, int] = {}  # and that decision's place
        # each PR's review comments, by its number: its last `reviewed` line's, as GitHub last gave them
        self.reviewed: dict[int, list[ReviewComment]] = {}

    def moved_in(self, e: logshapes.Moved) -> None:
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
                said: logshapes.Event = {"n": e["n"], "at": e["at"], "by": e["by"], "kind": "moved", "id": a["id"]}
                self.asks[a["id"]] = {**said, "text": a["text"], **({"type": a["type"]} if "type" in a else {})}
        for c in e.get("checks", []):
            # its result, made at the move: older than any later commit that names its ask, and newer than none
            r: logshapes.Event = {"n": e["n"], "at": e["at"], "by": c.get("by") or e["by"], "check": c["id"]}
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

    def old(self, e: logshapes.Event) -> None:
        """Apply what a line does to a task moved in from before the record.

        A `moved` line starts it (again), a `taken_up` one takes a follow-up, and any line that names a moved ask puts
        it under the ordinary rules.
        """
        self.ordinary.update(a for a in self.names(e) if a in self.moved_asks)
        if logshapes.is_moved(e):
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

    def names(self, e: logshapes.Event) -> list[str | None]:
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

    def answer(self, q: str | None, e: logshapes.Event) -> None:
        if q in self.questions:
            self.questions[q]["answer"], self.questions[q]["by"] = e["text"], e["by"]

    def saved(self, e: logshapes.Event) -> None:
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

    def decided(self, e: logshapes.Event) -> None:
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

    def ran(self, e: logshapes.Event) -> None:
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

    def size(self, e: logshapes.Event) -> None:
        """Take in what kind of work the task is and where its PR goes.

        It's a `sized` line.

        The work is fixed once an ask has a commit: a line that would change it then is passed over. The route is
        fixed once given, with its scope, as listheader.set_route keeps a list's.
        """
        work = self.sized.get("work")
        if work is None or e.get("work", work) == work or not self.commits.named():
            given: logshapes.Event = {**e}
            if "route" in self.sized:
                given.pop("route", None), given.pop("scope", None)
            self.sized.update(given)

    def looked(self, e: logshapes.Event) -> None:
        """Take in a plan's reader starting, or what it found.

        A `reading` line (the first for each agent and plan is kept) or a `read` one (each kept).
        """
        if e["kind"] == "reading":
            self.reading.setdefault((e["agent"] or "", e["plan"]), e)
        else:
            self.reads.append(e)

    def on_github(self, e: logshapes.Event) -> None:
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

    def described(self, e: logshapes.Event) -> None:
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

    def asked(self, e: logshapes.Event) -> None:
        """Keep a question, reworded or new: a reworded one keeps its answer."""
        was = self.questions.get(e["id"])
        said, by = (was["answer"], was["by"]) if was else (None, None)
        q: records_task.Question = {
            "id": e["id"],
            "text": e["text"],
            "pick": e.get("pick"),
            "button": e.get("button"),
            "ask": e.get("ask"),
            "answer": said,
            "by": by,
        }
        self.questions[e["id"]] = q

    def went_on(self, e: logshapes.Event) -> None:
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

    def take(self, e: logshapes.Event) -> None:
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


def gather_lines(events: Iterable[logshapes.Event]) -> tuple[TaskLines, set[str]]:
    """Return the log's lines taken in order, and the projects its commits were made in, by key."""
    log = TaskLines()
    projects: set[str] = set()  # where the default files are read
    for e in events:
        log.take(e)
        if e.get("kind") == "commit" and e.get("repo"):
            projects.add(str(e.get("repo")))
    return log, projects
