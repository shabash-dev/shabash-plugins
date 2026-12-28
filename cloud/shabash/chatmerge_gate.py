"""Decide when a session's own branch may go into the default branch.

It's one rule for both who merge it: the hooks' gate on Claude's `gh pr merge` (plugin/hooks/mergestage.py) and the
Merge Shabash offers on its row (review.hold_sessions). Every thread of the chat is finished and its PR merged into
the branch (or its commits carried in by another merged PR, or it has nothing to bring in), none the person closed is
waited for, no PR into the branch is still open, and the branch has every commit of the default but what it took in
the last levers.MERGE_BEHIND_DEFAULT_HOURS_MAX hours. No tests of its own are asked for: a chat's branch has none, its
threads were each tested before they merged in.

  held(run, named, head, default, rec, company, home, pr)  why it waits, as (short reason, the sentence), or None
  held_until(run, named, head, ...)                         the same, with the moment a yes stops being true
  is_thread_closed(home, tid)                               whether the person closed thread tid
  closed_threads(home)                                      every thread the person closed, read in one pass
  is_thread_parked(home, tid)                               whether the person parked thread tid, in the chat holding it
  parked_of(home, tids)                                     which of tids the person parked, read in one pass

run(argv) asks GitHub through gh with argv and answers (its output, "") or (None, why it couldn't be read): each
caller's own way of running gh (the hook's within its time limit).

It imports only the standard library and modules the hooks carry too, so the hooks carry a copy
(plugin/hooks/chatmerge_gate.py, made by mac/build.sh).
"""

from __future__ import annotations

import json, os, subprocess, threading, time, urllib.parse
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime

import base, commitmarks, kinds, levers, own, prmarks, programpaths, programruns, threadid, threadstore
from base import json_records, tests_way  # each JSONL line's record; how Claude is told to run tests

TYPE_CHECKING = False
if TYPE_CHECKING:
    from records_row import ChatBranch
    from collections.abc import Mapping
    from typing import Callable

    Run = Callable[[list[str]], tuple["str | None", str]]
    TipsRead = Future[tuple["set[str] | None", "dict[str, str | None]", str]]  # _landed's answer, read beside the PRs

NO_DEFAULT = "git doesn't name the default branch"  # held's short reason until git names it (review.session_held)
UNREAD = "Shabash couldn't read the chat's PRs"  # held's short reason when GitHub couldn't be read: nothing decided

CHAT_DECISIONS = (
    "chat-decisions"  # <session>-<ns>.json each: a decision a chat asked for, waiting for the app (session_event)
)


# the PRs each branch's tip commit is in, as GitHub links them: a merged PR into the chat's branch that brought it.
# A commit is in a handful (its own PR, a later one that carried it, the chat's into main): 20 is GraphQL's page, far
# past that. A standalone count here, as the hooks' copy can't import levers.py
PRS_PER_TIP = 20


def classify_merge(base: str, head: str, default: str | None, chat_branches: set[str]) -> str:
    """Say which kind of merge a PR is, from its base and head branches.

    The kinds are mergestage.py's table; a Merge press's job asks it too (srv_job_asked.merges_of). "unknown" when the
    base isn't a chat's branch and the default branch isn't known.
    """
    if base in chat_branches:
        return "thread"
    if not default:
        return "unknown"
    if base != default:
        return "other"
    return "session" if head in chat_branches else "main"


def _query(n: int) -> str:
    """Write the one GitHub query that reads several task branches' tips and the PRs each tip is in.

    It's GraphQL: for each of n thread branches ($b0...), by its ref (refs/heads/<name>), its tip commit and the PRs
    GitHub links that commit to, with each one's state and base; the ref null when the branch is gone from GitHub.

    Asked of each tip, never of every merged PR's commits: those can number thousands, past the hook's seconds, and a
    page of the newest misses any PR older than it.
    """
    refs = "".join(
        f"b{i}:ref(qualifiedName:$b{i}){{target{{oid ...on Commit{{associatedPullRequests(first:{PRS_PER_TIP})"
        "{nodes{state baseRefName}}}}}"
        for i in range(n)
    )
    params = "".join(f",$b{i}:String!" for i in range(n))
    return f"query($owner:String!,$name:String!{params}){{repository(owner:$owner,name:$name){{{refs}}}}}"


def _landed(
    run: Run, head: str, default: str, branches: list[str]
) -> tuple[set[str] | None, dict[str, str | None], str]:
    """Read which task branches' tip commits a merged PR brought into the session's branch or the default.

    It gives (those tip commits; each branch's tip commit, or None when it's gone; ""), or (None, {}, why GitHub
    couldn't be read).

    A PR into default counts as well as one into head: once a commit is on the default branch GitHub links it only to
    the PR that brought it there, a chat's earlier PR into it, which this gate held until its threads were in, as a
    chat's branch can go into the default branch more than once.

    It's one read, however many branches: every read of the merge gate shares one hook's few seconds
    (mergegate.GH_SECONDS), which one call per thread would run past.
    """
    if not branches:
        return set(), {}, ""
    argv = ["api", "graphql", "-F", "owner={owner}", "-F", "name={repo}"]
    for i, b in enumerate(branches):
        argv += ["-f", f"b{i}=refs/heads/{b}"]  # as text: -F would read a name like "123" as a number, or "@x" a file
    said, why = run(argv + ["-f", f"query={_query(len(branches))}"])
    if said is None:
        return None, {}, why
    try:
        repo = base.find_value_at(json.loads(said), "data", "repository")
        if not isinstance(repo, dict):
            raise ValueError("no repository in the answer")
        targets = {b: (repo.get(f"b{i}") or {}).get("target") or {} for i, b in enumerate(branches)}
        tips = {b: t.get("oid") for b, t in targets.items()}
        landed = {
            str(t["oid"])
            for t in targets.values()
            if t.get("oid")
            and any(
                kinds.gh_pr_state(pr) == "MERGED" and pr.get("baseRefName") in (head, default)
                for pr in (t.get("associatedPullRequests") or {}).get("nodes") or []
            )
        }
    except (ValueError, KeyError, TypeError, AttributeError):
        return None, {}, "GitHub's answer about the threads' PRs wasn't JSON"
    return landed, tips, ""


def open_threads(rec: ChatBranch, home: str) -> list[str]:
    """List a session's tasks, leaving out those the person closed or parked.

    held says why.
    """
    threads, resolve = rec.get("threads") or [], threadid.load_resolver()
    away = parked_of(home, threads)
    closed = closed_threads(home)
    return [t for t in threads if t not in closed and (resolve(t) or t) not in away]


def threads_left(threads: list[str]) -> list[str]:
    """List which of these tasks aren't finished yet, by their checklists on this Mac.

    No GitHub. held's first test, and the merged note's (chat_branch.into_main).
    """
    import listprogress, listread  # lazy: start-up

    return [t for t in threads if not listprogress.is_work_finished(listread.by_id(t))]


def still_open(threads: list[str]) -> str:
    """Say what's still open on each of these tasks' checklists, the first three steps of each.

    It's in listprogress.left_said's words, so Claude finishes those rather than guessing which step holds the merge.
    """
    import listprogress, listread  # lazy: start-up

    def one(t: str) -> str:
        c = listread.by_id(t)
        return f"{t}: {listprogress.left_said(c, most=3)}" if c else f"{t}: no list on this Mac"

    return "Still open: " + " · ".join(one(t) for t in threads) + "."


def at_once(run: Run, asks: Mapping[str, list[str]]) -> dict[str, tuple[str | None, str]]:
    """Run several reads at the same time and return each one's answer by its name.

    Each of asks' reads runs in its own thread: the hook waits for the slowest, not their sum, so the reads together
    meet the hook's one deadline (mergegate.GH_SECONDS).
    """
    said: dict[str, tuple[str | None, str]] = {}
    reads_ = [threading.Thread(target=lambda n=n, a=a: said.__setitem__(n, run(a))) for n, a in asks.items()]
    for th in reads_:
        base.start_thread(th)
    for th in reads_:
        th.join()
    return said


def held(
    run: Run,
    named: str,
    head: str,
    default: str,
    rec: ChatBranch,
    company: str,
    home: str,
    pr: Mapping[str, object] | None = None,
    folder: str | None = None,
    deadline: float | None = None,
    why: str = "chat-tracking",
) -> tuple[str, str] | None:
    """Return why a session's branch can't go into the default branch yet, or None when it can.

    Why is (short reason, the sentence). The branch can go in once:
    - every thread is finished and its PR merged into the branch; or its branch's commits were carried in by another
      merged PR (_landed); or every commit of its is already on the default branch (_on_default, read with git in folder,
      the caller's checkout of the repo, before deadline (time.monotonic()), for the caller's read reason why); or it has
      nothing to bring in (_not_brought_in);
    - no PR into it is still open;
    - it has every commit of the default but those the default took since it moved past their merge base, at most
      levers.MERGE_BEHIND_DEFAULT_HOURS_MAX hours ago (read at once from GitHub).

    A thread the person closed or parked isn't waited for: closing it says it won't come into the branch, and parking
    it files it for later, under Not started. Nor is the thread this PR (pr: {number, body} as gh lists it, when the
    caller has it) is the work of: its job is this merge, so it finishes with it.
    """
    return held_until(run, named, head, default, rec, company, home, pr, folder, deadline, why)[0]


def held_until(
    run: Run,
    named: str,
    head: str,
    default: str,
    rec: ChatBranch,
    company: str,
    home: str,
    pr: Mapping[str, object] | None = None,
    folder: str | None = None,
    deadline: float | None = None,
    why: str = "chat-tracking",
) -> tuple[tuple[str, str] | None, float]:
    """Return what held says of a session's branch, and when time alone makes it untrue.

    When is in seconds since the epoch, for a caller that keeps the answer (review.hold_sessions): a yes to a branch
    behind the default lasts until the default's oldest commit it lacks is levers.MERGE_BEHIND_DEFAULT_HOURS_MAX hours
    old. inf for a hold, or a yes to a branch that isn't behind: only an event changes those.
    """
    import listindex  # lazy: start-up

    landing = prmarks.of_pr(company, pr, home) if pr else None
    threads = [t for t in open_threads(rec, home) if t != landing]
    left = threads_left(threads)
    if left:
        return (
            "a thread of this chat isn't finished",
            f"{named} brings this chat's branch into `{default}`, and these of its threads aren't finished: "
            f"{', '.join(left)}. Finish them and merge their PRs into `{head}` first. " + still_open(left),
        ), float("inf")
    # every open thread's branch tips are read while the PRs are, not after them: the reads share one deadline
    # (mergegate.GH_SECONDS), which a third round in a row of about a second each would pass. The answer is used
    # only for the threads the merged PRs don't account for.
    branches = listindex.threads_of_branches(company)
    resolve = threadid.load_resolver()
    owners = {b: resolve(o) for b, o in branches.items()}  # each branch's thread, resolved once
    mine = {t: [b for b, o in owners.items() if o == t] for t in threads}
    pool = ThreadPoolExecutor(1)  # its result() raises what the read raised; shutdown waits for it on every return
    tips_read = pool.submit(_landed, run, head, default, [b for t in threads for b in mine[t]])
    try:
        local = Local(folder, deadline, why)
        prs = _read_prs(run, head, default, company, home)
        hold = _held_after(prs, named, head, default, threads, mine, tips_read, company, home, local)
        return hold, float("inf") if hold or isinstance(prs, str) else prs.until
    finally:
        pool.shutdown(wait=True)


class PrsRead:
    """Hold what GitHub says of the PRs into a chat's branch, and how far it is behind the default branch.

    still: the PRs into it still open; merged, the threads of those merged into it; commits, how many the default branch has that
    it doesn't; until, when being behind starts to hold it, in seconds since the epoch: MERGE_BEHIND_DEFAULT_HOURS_MAX after
    the default branch moved past their merge base (inf when it isn't behind, -inf where GitHub lists no date). A plain
    class: the hooks carry this file and don't import typing."""

    __slots__ = ("still", "merged", "commits", "until")

    def __init__(self, still: list[int], merged: set[str | None], commits: int, until: float) -> None:
        self.still, self.merged, self.commits, self.until = still, merged, commits, until


def _read_prs(run: Run, head: str, default: str, company: str, home: str) -> PrsRead | str:
    """The PRs into head and how far behind default it is, read at once; or why they couldn't be read.

    The behind date is the default branch's own next commit after the merge base (its first parent is that base),
    not the oldest commit listed, which a PR may have made long before it merged. GitHub lists 250 commits at most:
    past that there's no date, and the branch is held.
    """
    said = at_once(
        run,
        {
            "open": ["pr", "list", "--base", head, "--state", "open", "--json", "number"],
            "merged": ["pr", "list", "--base", head, "--state", "merged", "--limit", "200", "--json", "number,body"],
            "behind": [
                "api",
                # quoted: git allows # and % in a branch name, which a URL path would cut or decode
                f"repos/{{owner}}/{{repo}}/compare/{urllib.parse.quote(head)}...{urllib.parse.quote(default)}",
                "--jq",
                '.merge_base_commit.sha as $b | "\\(.ahead_by) \\([.commits[] | select(.parents[0].sha == $b)][0].commit.committer.date // "")"',
            ],
        },
    )
    try:
        opened, listed = json.loads(said["open"][0] or ""), json.loads(said["merged"][0] or "")
        if not (isinstance(opened, list) and isinstance(listed, list)):
            raise ValueError("no list of PRs in the answer")  # not known, never none open
        still = [x["number"] for x in opened]
        merged = {prmarks.of_pr(company, x, home) for x in listed}
        count, *moved_at = (said["behind"][0] or "").split()
        commits = int(count)
        until = float("inf") if not commits else float("-inf")
        if commits and moved_at:
            until = base.parse_iso(moved_at[0]).timestamp() + levers.MERGE_BEHIND_DEFAULT_HOURS_MAX * 3600
    except (ValueError, KeyError, TypeError):
        return said["open"][1] or said["merged"][1] or said["behind"][1] or "gh gave no answer"
    return PrsRead(still, merged, commits, until)


def _not_brought_in(
    threads: list[str],
    merged: set[str | None],
    mine: dict[str, list[str]],
    tips_read: TipsRead,
    default: str,
    company: str,
    home: str,
    local: Local | None,
) -> list[str] | tuple[str]:
    """Return the threads whose work isn't in the chat's branch yet, or why their tips couldn't be read.

    Why comes as a tuple of one string.

    A thread is in once any of these holds:
    - its own PR merged into the branch, by its stamp or ID line;
    - a merged PR brought in its branch's tip commit, matched by the tip's commit ID among the PRs GitHub links it
      to, so commits pushed straight to the chat's branch with no PR never count;
    - every commit of its is on the default branch already, with no branch of its on GitHub to bring more (one
      committed straight to the default branch, or cherry-picked into another PR), read in local's checkout;
    - it has nothing to bring in: no commit, no PR and no branch on GitHub (threadstore.has_work).
    """
    out = [t for t in threads if t not in merged]
    landed, tips, why = tips_read.result() if out else (set(), {}, "")
    if landed is None:
        return (why,)
    out = [t for t in out if not any(tips.get(b) in landed for b in mine[t] if tips.get(b))]
    if out and local and local.folder:
        marks = commitmarks.read_stamps(home)  # read once, for every thread left
        out = [
            t
            for t in out
            if any(tips.get(b) for b in mine[t]) or not _on_default(local, default, marks, company, t, mine[t])
        ]
    return [t for t in out if threadstore.has_work(home, t, [b for b in mine[t] if tips.get(b)], company)]


def _held_after(
    prs: PrsRead | str,
    named: str,
    head: str,
    default: str,
    threads: list[str],
    mine: dict[str, list[str]],
    tips_read: TipsRead,
    company: str,
    home: str,
    local: Local | None = None,
) -> tuple[str, str] | None:
    """Hold a merge by the PRs into its branch, then its threads, then how far behind it is.

    prs is what _read_prs said of them, read while the threads' branch tips are; tips_read is that read."""
    if isinstance(prs, str):
        return (
            UNREAD,
            f"{named} waits until Shabash can see every PR into `{head}` merged and the branch up to date with "
            f"`{default}`, and it couldn't read them: {prs}. Fix what it says, then try again.",
        )
    if prs.still:
        return (
            "PRs into this chat's branch are still open",
            f"{named} brings this chat's branch into `{default}`, and PRs into `{head}` are still open: "
            f"{', '.join(f'#{n}' for n in prs.still)}. Merge or close them first.",
        )
    out = _not_brought_in(threads, prs.merged, mine, tips_read, default, company, home, local)
    if isinstance(out, tuple):
        return (
            UNREAD,
            f"{named} waits until Shabash can see whether {', '.join(t for t in threads if t not in prs.merged)}'s "
            f"commits came in through a PR merged into `{head}`, and it couldn't read them: {out[0]}. Fix what it "
            "says, then try again.",
        )
    if out:
        return (
            "a thread of this chat has no PR merged into its branch",
            f"{named} brings this chat's branch into `{default}`, and these of its threads have no PR merged into "
            f"`{head}`: {', '.join(out)}. Each one's PR has to be merged into `{head}` first.",
        )
    # behind only by what the default branch took in its last levers.MERGE_BEHIND_DEFAULT_HOURS_MAX hours: let it in
    if time.time() > prs.until:
        n = prs.commits
        return (
            f"this chat's branch is behind {default}",
            f"`{head}` is {n} commit{'s' if n != 1 else ''} behind `{default}`: merge `origin/{default}` into "
            f"it (it's on GitHub: merge rather than rebase, so nothing is force-pushed), run the tests {tests_way()}, push, then try again.",
        )
    return None


class Local:
    """Git in the caller's checkout of a repo, with each call held to the time left.

    folder is the checkout, and why its read reason (the hook's chat-tracking, the app's review). Each call runs
    within what's left before deadline (time.monotonic(); none: 2 seconds a call), and never longer than 2 seconds.
    """

    def __init__(self, folder: str | None, deadline: float | None, why: str) -> None:
        self.folder, self.deadline, self.why = folder, deadline, why

    def git(self, *a: str) -> str | None:
        """git's output, or None when it failed, ran out of time or there was none left: it can't say."""

        left = 2.0 if self.deadline is None else min(2.0, self.deadline - time.monotonic())
        if not self.folder or left < 0.2:
            return None
        try:
            r = programruns.run_captured(
                [programpaths.require_program("git"), "-C", self.folder, *a], self.why, timeout=left
            )
        except (OSError, subprocess.TimeoutExpired):  # no git, or too slow: it can't say, and the hold stands
            return None
        return r.stdout if r.returncode == 0 else None


def _on_default(
    local: Local, default: str, marks: commitmarks.Marks, company: str, tid: str, branches: list[str]
) -> bool:
    """Whether everything a task made in this repo is already on the default branch.

    It goes by origin/<default> as git in the caller's checkout has it. What thread tid made is each commit stamped
    for it here (commit-marks.jsonl, its repo this company or, from a build before repos were kept, none; a rebase's
    copy in place of what it replaced) and each branch of its on this Mac (branches: what the person or an agent
    without Shabash's hooks committed there is never stamped).

    On it means as itself, or as a commit there with the same change (git's --cherry-pick, as a cherry-pick leaves
    it). False with no commit stamped, or a git that can't say: the hold stands as it would without this.
    """
    replaced = {m["copy_of"] for m in marks if isinstance(m.get("copy_of"), str)}  # a rebase's copy stands in for it
    resolve = threadid.load_resolver()
    heads = [
        str(m["sha"])
        for m in marks
        if resolve(m.get("id")) == tid
        and m.get("sha")
        and m.get("sha") not in replaced
        and m.get("repo") in (None, company)
    ]
    if not heads:
        return False
    for b in branches:
        # a branch of its only on this Mac: its tip, with every commit under it, must be in too
        # (nothing listed: no such branch here; None: git can't say)
        tip = local.git("for-each-ref", "--format=%(objectname)", f"refs/heads/{b}")
        if tip is None:
            return False
        heads += tip.split()
    for h in dict.fromkeys(heads):
        # the commits under h that origin/<default> has neither as themselves nor as their change: none, or it's not in
        left = local.git(
            "log", "--cherry-pick", "--right-only", "--no-merges", "--format=%H", f"origin/{default}...{h}"
        )
        if left is None or left.split():
            return False
    return True


def is_thread_parked(home: str, tid: str) -> bool:
    """Whether the person parked a task and nothing has taken it up since.

    Of every mark naming thread tid, by its ID, in every chat the hooks' store says took it up or filed it
    (threadstore's sessions), the latest says parked, as a park writes it (parks.park_later).

    Named again, or started from Not started in any chat, a later mark says nothing of the park, the comparison Not
    started makes (backlog.filed_items). A parked thread never holds its chat's branch from the default branch.
    """
    tid = threadid.resolve_any_id(tid) or tid
    return tid in parked_of(home, [tid])


def parked_of(home: str, tids: list[str]) -> set[str]:
    """Return which of these tasks the person parked, read in one pass.

    The threads are tids, given back as resolved IDs, each parked as is_thread_parked says. The store and each chat's
    marks are read once, and each ID resolved once, however many threads:

    Asked one thread at a time, a chat of many threads resolves IDs (each a look at a file) in proportion to threads
    times marks, past the merge hook's deadline.
    """
    resolve = threadid.load_resolver()  # the map read once for every ID here, not once an ID
    want = {resolve(t) or t for t in tids}
    # each chat's wanted threads it took up or filed: only those of its marks count, as parked reads them
    named_by = {
        sid: want & {resolve(x) for x in (c.get("threads") or []) + (c.get("filed") or [])}
        for sid, c in threadstore.read_store(home)["sessions"].items()
    }
    last: dict[str, tuple[int, bool]] = {}  # each thread's latest mark naming it: (when, whether it parked)
    for sid, its in named_by.items():
        if not its:
            continue
        try:
            lines = own.read_lines(os.path.join(home, "marks", sid + ".jsonl"))
        except OSError:  # that chat's marks gone: it says nothing
            continue
        for m in json_records(lines):  # a line cut off mid-write holds no mark; the whole ones do
            t, named = m.get("t"), resolve(m.get("id"))
            if named in its and isinstance(t, int):
                if named not in last or t >= last[named][0]:
                    last[named] = (t, bool(m.get("parked")))
    return {t for t, (_, p) in last.items() if p}


def is_thread_closed(home: str, tid: str) -> bool:
    """Whether the person closed a task and hasn't opened it again since.

    Thread tid's row was dropped, as a chat's close hands it to the app (still waiting in CHAT_DECISIONS) or as the
    app decided it (decisions.json).

    A close asked this turn and not yet handed over isn't here: pending_closes has it, for its own chat.
    """
    return tid in closed_threads(home)


def closed_threads(home: str) -> set[str]:
    """Return every task the person closed and hasn't opened again since.

    It's the rule is_thread_closed keeps. decisions.json and the closes still waiting are each read once, however many tasks the caller asks about.
    """
    handed = {_thread_named(k) for k, _ in _handed(home)}
    work, threads = _decided(home)
    decided = {_thread_named(k) for k, v in work.items() if _away(v)}
    return (handed | {t for t in decided if _state(threads.get(t)) != "open"}) - {""}


def _thread_named(key: str) -> str:
    """Return the thread ID a decision's key names, or "" when it's about something else.

    A thread's key is "<company>|thread:<id>".
    """
    return key.partition("|thread:")[2]


def let_go(home: str, since: Mapping[str, float]) -> set[str]:
    """Return which of these waiting tasks the person closed or started, and hasn't opened again since.

    They wait to start or be carried on. Closed means its row, its item in Not started, or the thread itself; started
    means from Not started.

    since is {thread id: when it last got new work, in seconds}, its filing or what its caller counts; a close from
    before that is over. A close a chat handed over and the app hasn't taken yet goes by the same times.

    It's only for offering work: a thread let go in Not started and taken up by a chat all the same is under way, so
    the merge gate, which reads is_thread_closed, still waits for it.

    Not started goes by the same rule (web/app/notstarted.js, letGo).
    """
    work, threads = _decided(home)
    rows: dict[str, list[object]] = {}  # thread:<id> or not-started:thread:<id> -> its decisions, one a company
    for k, v in (*work.items(), *_handed(home)):
        rows.setdefault(k.partition("|")[2], []).append(v)

    def over(t: str) -> bool:
        said = threads.get(t)
        opened = _seconds(said) if _state(said) == "open" else -1
        closes = [said, *rows.get(kinds.thread_key(t), []), *rows.get(kinds.not_started_key(kinds.thread_key(t)), [])]
        gone = [_seconds(d) for d in closes if _away(d) or _state(d) == "started"]
        return any(at >= int(since[t]) and at > opened for at in gone)

    return {t for t in since if over(t)}


_COMMITTED: tuple[commitmarks.Marks, dict[str, float]] | None = None


def read_commit_times(home: str) -> dict[str, float]:
    """Return when each task's newest commit was made, by the stamps the hooks wrote.

    It's {thread id: seconds}, for commits on any branch, as marks.thread_commits reads them:

    A commit's time is its first stamp's, and its last stamp says whose it is, so one stamped again, claimed later,
    given to another thread or taken back is no new work of the thread's. Nor is a rebase's copy. Read again only when
    the file changes: a folder of repos asks once for each.
    """
    global _COMMITTED
    stamps = commitmarks.read_stamps(home)
    if _COMMITTED is None or _COMMITTED[0] is not stamps:
        _COMMITTED = (stamps, _newest_commits(stamps))
    return _COMMITTED[1]


def _newest_commits(stamps: commitmarks.Marks) -> dict[str, float]:
    """committed, from the stamps in the order they were written."""
    made: dict[str, float] = {}  # each commit's first stamp's time
    whose: dict[str, object] = {}  # and the thread its last stamp names; none once taken back
    copies: set[str] = set()  # a rebase's copies, however often and in whatever order one is stamped
    for m in stamps:
        sha, at = m.get("sha"), _moment(m.get("at"))
        if not isinstance(sha, str):
            continue
        if m.get("copy_of"):
            copies.add(sha)
        if at is not None:
            made.setdefault(sha, at)
        if m.get("id") or m.get("unfiled"):
            whose[sha] = None if m.get("unfiled") else m.get("id")
    out: dict[str, float] = {}
    resolve = threadid.load_resolver()  # read once for every stamp, not once a stamp (a stat each: 5,100 a prompt)
    for sha, named in whose.items():
        tid = resolve(named)
        if tid and sha in made and sha not in copies:
            out[tid] = max(out.get(tid, 0), made[sha])
    return out


def _moment(ts: object) -> float | None:
    """Turn an ISO time into seconds, or None when it doesn't read.

    It reads one as the engine's clock.parse_moment does (the hooks have no common): local when it names no zone, a
    date alone its noon.
    """
    text = str(ts or "").replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(text + "T12:00:00" if len(text) == 10 else text).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def _seconds(d: object) -> float:
    """When a decision was made, in seconds; one with no time that reads holds whatever came after it."""
    at = _moment(d.get("at")) if isinstance(d, dict) else None
    return float("inf") if at is None else at


def _state(d: object) -> object:
    return d.get("state") if isinstance(d, dict) else None


def _away(d: object) -> bool:
    return _state(d) in ("dropped", "archived")


def _handed(home: str) -> list[tuple[str, object]]:
    """List the closes that sessions handed over and the app hasn't taken yet.

    Each comes with its row's key, from CHAT_DECISIONS.
    """
    d = os.path.join(home, CHAT_DECISIONS)
    try:
        waiting = [f for f in own.list_folder(d) if f.endswith(".json")]
    except OSError:  # none waiting
        return []
    out: list[tuple[str, object]] = []
    for f in waiting:
        try:
            with own.open_text(os.path.join(d, f)) as fh:
                changes = base.ensure_list(base.find_value_at(json.load(fh), "changes"))
            out += [(str(base.find_value_at(c, "id")), c) for c in changes if _away(c)]
        except (OSError, ValueError):  # taken by the app meanwhile, or not one: skipped
            continue
    return out


def _decided(home: str) -> tuple[dict[str, object], dict[str, object]]:
    """Return the person's decisions on rows and on tasks, each by key.

    They're read from decisions.json; none when there's no file yet.
    """
    try:
        with own.open_text(os.path.join(home, "decisions.json")) as fh:
            kept = json.load(fh)
        return base.ensure_object(base.find_value_at(kept, "work")), base.ensure_object(
            base.find_value_at(kept, "threads")
        )
    except (OSError, ValueError):  # no decisions yet
        return {}, {}
