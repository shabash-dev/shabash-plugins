"""When a chat's own branch may go into the default branch, one rule for both who merge it: the hooks' gate on Claude's
`gh pr merge` (plugin/hooks/mergestage.py) and the Merge Shabash offers on its row (review.hold_sessions). Every thread of the chat finished
and its PR merged into the branch (or its commits carried in by another merged PR), none the person closed waited for,
no PR into the branch still open, and the branch has every commit of the default but what it took in the last
levers.MERGE_BEHIND_DEFAULT_HOURS_MAX hours. No tests of its own are asked for: a chat's branch has none, its
threads were each tested before they merged in.

  held(run, named, head, default, rec, company, home, pr)  why it waits, as (short reason, the sentence), or None
  closed(home, tid)                                         whether the person closed thread tid
  parked(home, tid)                                         whether the person parked thread tid, in the chat holding it
  parked_of(home, tids)                                     which of tids the person parked, read in one pass

run(argv) asks GitHub through gh with argv and answers (its output, "") or (None, why it couldn't be read): each
caller's own way of running gh (the hook's within its time limit).

Standalone (the standard library, checklist, prmarks, threadid and own), so the hooks carry a copy (plugin/hooks/chatmerge_gate.py,
made by mac/build.sh)."""

from __future__ import annotations

import json, os, threading
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone

import base, kinds, levers, own, prmarks, threadid, threadstore
from base import json_records, tests_way  # each JSONL line's record; how Claude is told to run tests

TYPE_CHECKING = False
if TYPE_CHECKING:
    from records_row import ChatBranch
    from collections.abc import Mapping
    from typing import Callable

    Run = Callable[[list[str]], tuple["str | None", str]]
    TipsRead = Future[tuple["set[str] | None", "dict[str, str | None]", str]]  # _landed's answer, read beside the PRs

UNREAD = "Shabash couldn't read the chat's PRs"  # held's short reason when GitHub couldn't be read: nothing decided

CHAT_DECISIONS = (
    "chat-decisions"  # <session>-<ns>.json each: a decision a chat asked for, waiting for the app (session_event)
)


# the PRs each branch's tip commit is in, as GitHub links them: a merged PR into the chat's branch that brought it.
# A commit is in a handful (its own PR, a later one that carried it, the chat's into main): 20 is GraphQL's page, far
# past that. A standalone count here, as the hooks' copy can't import levers.py
PRS_PER_TIP = 20


def kind(base: str, head: str, default: str | None, chat_branches: set[str]) -> str:
    """Which merge this is (mergestage.py's table; a Merge press's job asks it too: srv_job_asked.merges_of), from the PR's base and head branches; "unknown" when the base isn't a
    chat's branch and the default branch isn't known."""
    if base in chat_branches:
        return "thread"
    if not default:
        return "unknown"
    if base != default:
        return "other"
    return "session" if head in chat_branches else "main"


def _query(n: int) -> str:
    """The one GraphQL read: for each of n thread branches ($b0...), by its ref (refs/heads/<name>), its tip commit and
    the PRs GitHub links that commit to, with each one's state and base; the ref null when the branch is gone from
    GitHub. Asked of each tip, never of every merged PR's commits: those can number thousands, past the hook's
    seconds, and a page of the newest misses any PR older than it."""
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
    """(the branches' tip commits a merged PR into head brought, or into default: once a commit is on the default
    branch GitHub links it only to the PR that brought it there, a chat's earlier PR into it, which this gate held
    until its threads were in, as a chat's branch can go into the default branch more than once; each branch's tip
    commit or None when it's gone; "") in one read, however many branches: every read of the merge gate shares one
    hook's few seconds (mergegate.GH_SECONDS), which one call per thread would run past. Else (None, {}, why GitHub
    couldn't be read)."""
    if not branches:
        return set(), {}, ""
    argv = ["api", "graphql", "-F", "owner={owner}", "-F", "name={repo}"]
    for i, b in enumerate(branches):
        argv += ["-f", f"b{i}=refs/heads/{b}"]  # as text: -F would read a name like "123" as a number, or "@x" a file
    said, why = run(argv + ["-f", f"query={_query(len(branches))}"])
    if said is None:
        return None, {}, why
    try:
        repo = json.loads(said)["data"]["repository"]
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
    """The chat's threads, leaving out a thread the person closed or parked (held says why)."""
    threads = rec.get("threads") or []
    away = parked_of(home, threads)
    return [t for t in threads if not closed(home, t) and (threadid.resolve(t) or t) not in away]


def threads_left(threads: list[str]) -> list[str]:
    """Of these threads, the ones not finished yet, by their lists on this Mac: no GitHub. held's first test, and the
    merged note's (chat_branch.into_main)."""
    import listprogress, listread

    return [t for t in threads if not listprogress.ready(listread.by_id(t))]


def still_open(threads: list[str]) -> str:
    """What's open on each of these threads' lists (listprogress.left_said), its first three, so Claude finishes those
    rather than guessing which step holds the merge."""
    import listprogress, listread

    def one(t: str) -> str:
        c = listread.by_id(t)
        return f"{t}: {listprogress.left_said(c, most=3)}" if c else f"{t}: no list on this Mac"

    return "Still open: " + " · ".join(one(t) for t in threads) + "."


def at_once(run: Run, asks: Mapping[str, list[str]]) -> dict[str, tuple[str | None, str]]:
    """Each of asks' reads run at the same time, each in its own thread, answered by its name: the hook waits for the
    slowest, not their sum, so the reads together meet the hook's one deadline (mergegate.GH_SECONDS)."""
    said: dict[str, tuple[str | None, str]] = {}
    reads_ = [threading.Thread(target=lambda n=n, a=a: said.__setitem__(n, run(a))) for n, a in asks.items()]
    for th in reads_:
        base.start_thread(th)
    for th in reads_:
        th.join()
    return said


def hours_since(at: str) -> float:
    """Hours from GitHub's time at (ISO 8601, as `2026-11-21T18:02:11Z`) to now."""
    return (datetime.now(timezone.utc) - base.parse_iso(at)).total_seconds() / 3600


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
    """A chat's branch into the default branch: every thread finished and its PR merged into the branch (or its
    branch's commits carried in by another merged PR, _carried, or every commit of its already on the default branch,
    _on_default, read with git in folder, the caller's checkout of the repo, before deadline (time.monotonic()), for
    the caller's read reason why), no PR into it still open, and the branch has every
    commit of the default but those it took since it moved past their merge base, at most
    levers.MERGE_BEHIND_DEFAULT_HOURS_MAX hours ago (read at once from GitHub). A thread the person closed or parked isn't waited for: closing it
    says it won't come into the branch, and parking it files it for later, under Not started. Nor is the thread
    this PR (pr: {number, body} as gh lists it, when the caller has it) is the work of: its job is this merge, so it
    finishes with it."""
    import listindex

    landing = prmarks.of_pr(company, pr, home) if pr else None
    threads = [t for t in open_threads(rec, home) if t != landing]
    left = threads_left(threads)
    if left:
        return (
            "a thread of this chat isn't finished",
            f"{named} brings this chat's branch into `{default}`, and these of its threads aren't finished: "
            f"{', '.join(left)}. Finish them and merge their PRs into `{head}` first. " + still_open(left),
        )
    # every open thread's branch tips are read while the PRs are, not after them: the reads share one deadline
    # (mergegate.GH_SECONDS), which a third round in a row of about a second each would pass. The answer is used
    # only for the threads the merged PRs don't account for.
    branches = listindex.threads_of_branches(company)
    owners = {b: threadid.resolve(o) for b, o in branches.items()}  # each branch's thread, resolved once
    mine = {t: [b for b, o in owners.items() if o == t] for t in threads}
    pool = ThreadPoolExecutor(1)  # its result() raises what the read raised; shutdown waits for it on every return
    tips_read = pool.submit(_landed, run, head, default, [b for t in threads for b in mine[t]])
    try:
        local = Local(folder, deadline, why)
        return _held_after(run, named, head, default, threads, mine, tips_read, company, home, local)
    finally:
        pool.shutdown(wait=True)


class PrsRead:
    """Hold what GitHub says of the PRs into a chat's branch, and how far it is behind the default branch.

    still: the PRs into it still open; merged, the threads of those merged into it; commits, how many the default branch has that
    it doesn't; behind_hours, the hours since the default branch moved past their merge base (inf where GitHub lists
    no date). A plain class: the hooks carry this file and don't import typing."""

    __slots__ = ("still", "merged", "commits", "behind_hours")

    def __init__(self, still: list[int], merged: set[str | None], commits: int, behind_hours: float) -> None:
        self.still, self.merged, self.commits, self.behind_hours = still, merged, commits, behind_hours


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
                f"repos/{{owner}}/{{repo}}/compare/{head}...{default}",
                "--jq",
                '.merge_base_commit.sha as $b | "\\(.ahead_by) \\([.commits[] | select(.parents[0].sha == $b)][0].commit.committer.date // "")"',
            ],
        },
    )
    try:
        still = [x["number"] for x in json.loads(said["open"][0] or "")]
        listed = json.loads(said["merged"][0] or "")
        merged = {prmarks.of_pr(company, x, home) for x in listed}
        count, *moved_at = (said["behind"][0] or "").split()
        commits = int(count)
        behind_hours = 0.0 if not commits else hours_since(moved_at[0]) if moved_at else float("inf")
    except (ValueError, KeyError, TypeError):
        return said["open"][1] or said["merged"][1] or said["behind"][1] or "gh gave no answer"
    return PrsRead(still, merged, commits, behind_hours)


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
        marks = _stamps(home)  # read once, for every thread left
        out = [
            t
            for t in out
            if any(tips.get(b) for b in mine[t]) or not _on_default(local, default, marks, company, t, mine[t])
        ]
    return [t for t in out if threadstore.has_work(home, t, [b for b in mine[t] if tips.get(b)], company)]


def _held_after(
    run: Run,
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
    """Hold a merge once the threads' branch tips are being read, as held does.

    tips_read is that read. The PRs into head and how far behind default it is are read while the tips are, then
    each hold is checked in turn."""
    prs = _read_prs(run, head, default, company, home)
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
    if prs.commits and prs.behind_hours > levers.MERGE_BEHIND_DEFAULT_HOURS_MAX:
        n = prs.commits
        return (
            f"this chat's branch is behind {default}",
            f"`{head}` is {n} commit{'s' if n != 1 else ''} behind `{default}`: merge `origin/{default}` into "
            f"it (it's on GitHub: merge rather than rebase, so nothing is force-pushed), run the tests {tests_way()}, push, then try again.",
        )
    return None


class Local:
    """git in the caller's checkout of the repo (folder), for its read reason (why: the hook's chat-tracking, the
    app's review), each call within what's left before deadline (time.monotonic(); none: 2 seconds a call)."""

    def __init__(self, folder: str | None, deadline: float | None, why: str) -> None:
        self.folder, self.deadline, self.why = folder, deadline, why

    def git(self, *a: str) -> str | None:
        """git's output, or None when it failed, ran out of time or there was none left: it can't say."""
        import subprocess, time

        import flags, reads

        left = 2.0 if self.deadline is None else min(2.0, self.deadline - time.monotonic())
        if not self.folder or left < 0.2:
            return None
        try:
            r = reads.run_captured([flags.program("git"), "-C", self.folder, *a], self.why, timeout=left)
        except (OSError, subprocess.TimeoutExpired):  # no git, or too slow: it can't say, and the hold stands
            return None
        return r.stdout if r.returncode == 0 else None


def _stamps(home: str) -> list[dict[str, object]]:
    """Every commit stamp in commit-marks.jsonl, in order ([] with none yet)."""
    try:
        with own.open_text(os.path.join(home, "commit-marks.jsonl")) as fh:
            return list(json_records(fh))  # a line cut off mid-write holds no stamp; the whole ones do
    except OSError:  # nothing stamped yet: no commit of any thread to look at
        return []


def _on_default(
    local: Local, default: str, marks: list[dict[str, object]], company: str, tid: str, branches: list[str]
) -> bool:
    """Whether everything thread tid made in this repo is on origin/<default> as git in the caller's checkout has it:
    each commit stamped for it here (commit-marks.jsonl, its repo this company or, from a build before repos were kept,
    none; a rebase's copy in place of what it replaced) and each branch of its on this Mac (branches: what the person
    or an agent without Shabash's hooks committed there is never stamped). On it means as itself, or as a commit there
    with the same change (git's --cherry-pick, as a cherry-pick leaves it). False with no commit stamped, or a git that
    can't say: the hold stands as it would without this."""
    replaced = {m["copy_of"] for m in marks if isinstance(m.get("copy_of"), str)}  # a rebase's copy stands in for it
    heads = [
        str(m["sha"])
        for m in marks
        if threadid.resolve(m.get("id")) == tid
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


def parked(home: str, tid: str) -> bool:
    """Whether the person parked the thread tid: of every mark naming it, by its ID, in every chat the hooks' store
    says took it up or filed it (threadstore's sessions), the latest says parked, as a park writes it
    (parks.park_later). Named again, or started from Not started in any chat, a later mark says nothing of
    the park, the comparison Not started makes (backlog.filed_items). A parked thread never holds its chat's branch
    from the default branch."""
    tid = threadid.resolve(tid) or tid
    return tid in parked_of(home, [tid])


def parked_of(home: str, tids: list[str]) -> set[str]:
    """Which of the threads tids (as resolved) the person parked, as parked says, read in one pass: the store and each
    chat's marks once, and each ID resolved once, however many threads: asked one thread at a time, a chat of many
    threads resolves IDs (each a look at a file) in proportion to threads times marks, past the merge hook's
    deadline."""
    want = {threadid.resolve(t) or t for t in tids}
    # each chat's wanted threads it took up or filed: only those of its marks count, as parked reads them
    named_by = {
        sid: want & {threadid.resolve(x) for x in (c.get("threads") or []) + (c.get("filed") or [])}
        for sid, c in threadstore.read(home)["sessions"].items()
    }
    last: dict[str, tuple[int, bool]] = {}  # each thread's latest mark naming it: (when, whether it parked)
    for sid, its in named_by.items():
        if not its:
            continue
        try:
            with own.open_text(os.path.join(home, "marks", sid + ".jsonl")) as fh:
                for m in json_records(fh):  # a line cut off mid-write holds no mark; the whole ones do
                    t, named = m.get("t"), threadid.resolve(m.get("id"))
                    if named in its and isinstance(t, int):
                        if named not in last or t >= last[named][0]:
                            last[named] = (t, bool(m.get("parked")))
        except OSError:  # that chat's marks gone: it says nothing
            continue
    return {t for t, (_, p) in last.items() if p}


def closed(home: str, tid: str) -> bool:
    """Whether the person closed the thread tid: its row dropped, as a chat's close hands it to the app (still waiting
    in CHAT_DECISIONS) or as the app decided it (decisions.json), and the thread not opened again since. A close asked
    this turn and not yet handed over isn't here: pending_closes has it, for its own chat."""
    key = f"|thread:{tid}"
    if any(k.endswith(key) for k, _ in _handed(home)):
        return True
    work, threads = _decided(home)
    return _state(threads.get(tid)) != "open" and any(k.endswith(key) and _away(v) for k, v in work.items())


def let_go(home: str, since: Mapping[str, float]) -> set[str]:
    """Which of these threads, waiting to start or be carried on, the person closed (its row, its item in Not started,
    or the thread itself) or started from Not started, unless it was opened again since. since: {thread id: when it last
    got new work, in seconds}, its filing or what its caller counts; a close from before that is over. A close a chat
    handed over and the app hasn't taken yet goes by the same times. Only for offering work: a thread let go in Not
    started and taken up by a chat all the same is under way, so the merge gate, which reads closed, still waits for it.
    Not started goes by the same rule (web/app/notstarted.js, letGo)."""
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


_COMMITTED: tuple[tuple[str, int, int], dict[str, float]] | None = None


def committed(home: str) -> dict[str, float]:
    """{thread id: when its newest commit was made, in seconds}, by the hook's stamps on any branch, as
    marks.thread_commits reads them: a commit's time is its first stamp's, and its last stamp says whose it is, so one
    stamped again, claimed later, given to another thread or taken back is no new work of the thread's. Nor is a
    rebase's copy. Read again only when the file changes: a folder of repos asks once for each."""
    global _COMMITTED
    try:
        st = own.stat(os.path.join(home, "commit-marks.jsonl"))
    except OSError:  # nothing stamped yet
        return {}
    key = (home, st.st_mtime_ns, st.st_size)
    if _COMMITTED is None or _COMMITTED[0] != key:
        _COMMITTED = (key, _newest_commits(_stamps(home)))
    return _COMMITTED[1]


def _newest_commits(stamps: list[dict[str, object]]) -> dict[str, float]:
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
    moved = threadid.old_to_new()  # read once for every stamp, not once a stamp (a stat each: 5,100 a prompt)
    for sha, named in whose.items():
        tid = moved.get(named, named) if isinstance(named, str) else None  # threadid.resolve
        if tid and sha in made and sha not in copies:
            out[tid] = max(out.get(tid, 0), made[sha])
    return out


def _moment(ts: object) -> float | None:
    """An ISO time in seconds as the engine's clock.instant reads one (the hooks have no common): local when it names
    no zone, a date alone its noon; None when it doesn't read."""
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
    """The closes chats handed over that the app hasn't taken yet (CHAT_DECISIONS), each with its row's key."""
    d = os.path.join(home, CHAT_DECISIONS)
    try:
        waiting = [f for f in own.listdir(d) if f.endswith(".json")]
    except OSError:  # none waiting
        return []
    out: list[tuple[str, object]] = []
    for f in waiting:
        try:
            with own.open_text(os.path.join(d, f)) as fh:
                out += [(str(c.get("id")), c) for c in json.load(fh).get("changes") or [] if _away(c)]
        except (OSError, ValueError, AttributeError):  # taken by the app meanwhile, or not one: skipped
            continue
    return out


def _decided(home: str) -> tuple[dict[str, object], dict[str, object]]:
    """The person's decisions on rows and on threads (decisions.json), by key; none when there's no file yet."""
    try:
        with own.open_text(os.path.join(home, "decisions.json")) as fh:
            kept = json.load(fh)
        return kept.get("work") or {}, kept.get("threads") or {}
    except (OSError, ValueError, AttributeError):  # no decisions yet
        return {}, {}
