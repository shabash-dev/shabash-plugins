"""Commits and PRs stamped with the thread they're for, and the branch a commit or a new branch links to its
thread's list. Part of the prompt hook (session_event.py)."""

from __future__ import annotations

import os, json  # datetime and subprocess load where they're used: after most tool calls neither is needed
import agentio, agents, flags, levers, own, reads  # the hooks' shared modules, most of them copies of the engine's
import chat_marks, chat_place, shabash_line, tool_call  # the prompt hook's other parts (session_event.py)
from base import maybe_text, text

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    import threadlog
    from commit_asks import Asks, Changed
    from records import ListFile
    from session_types import Event, Place
    from typing import Optional, Tuple, TypedDict

    # a commit as its thread's log gets it: (thread id or None, sha, subject, branch, the repo's key)
    Logged = Tuple[Optional[str], str, str, Optional[str], Optional[str]]

    class PrStamp(TypedDict, total=False):
        """A PR stamped as it opened, one line of ~/.shabash/pr-marks.jsonl (stamp_pr): its thread (task and id),
        or no_thread when its branch says none."""

        number: int
        url: str
        sid: str
        how: str
        task: str
        id: str
        no_thread: bool
        branch: str
        repo: str
        at: str
        cwd: str


def cloud_commits(e: Event) -> list[tuple[str, str, str]] | None:
    """[(full sha, subject, branch)] a cloud step made, as cloudinbox.hand_on gives them from the cloud hook
    (cloud_hook.mjs commitsMade), each with a whole commit ID; None for any other event, whose commits come from git's
    reply here."""
    if e.get("cloud") is not True:
        return None
    out: list[tuple[str, str, str]] = []
    for c in e.get("commits") or []:
        sha, subj, br = (c.get("sha"), c.get("subject"), c.get("branch")) if isinstance(c, dict) else (None, None, None)
        if isinstance(sha, str) and len(sha) == 40 and all(ch in "0123456789abcdef" for ch in sha):
            out.append((sha, text(subj)[:120], br if isinstance(br, str) else ""))  # "": none, as git here says it
    return out


def store_commits(home: str, made: list[tuple[str | None, str | None]], repo: str | None = None) -> None:
    """Each thread's commits' branch, in the store by the thread's ID with the repo they're in (threadstore.committed).
    made: (branch, thread id) for each commit; repo: the key of the repo they were made in, None in a folder Shabash
    doesn't know, where nothing is stored (threadstore.committed)."""
    import threadstore

    for br, tid in made:
        if br and tid:
            threadstore.committed(home, tid, br, repo)


def stamp_commit(
    home: str,
    sid: str,
    e: Event,
    left: list[str] | None = None,
    waiting: str | None = None,
    rerun: list[tuple[str, str, int]] | None = None,
) -> list[tuple[str, str]] | None:
    """Each commit the command made, stamped with the session's task and its thread id, the full sha, the branch git
    printed it on and the repo's key: what Shabash matches the commit on later, by id (Robin, 13 Oct). The commits
    made, as (short sha, subject), or None; with waiting, only those left waiting for the task named next. rerun:
    given, each (thread, check, result line) whose pass before a commit wasn't carried to it is added to it
    (log_commits)."""
    cmd = tool_call.command(e)
    if not sid or not tool_call.COMMIT_CMD.search(tool_call.shell(cmd)):
        return None
    given = cloud_commits(e)  # a cloud step's, by the IDs git gave them there (cloudinbox.hand_on)
    got = (
        [(sha[:12], subj, br) for sha, subj, br in given]
        if given is not None
        else [
            (m.group(2)[:12], m.group(3).strip()[:120], m.group(1))
            for m in tool_call.COMMIT_REPLY.finditer(tool_call.reply(e))
        ]
    )
    cwd = tool_call.commit_dir(cmd, e.get("cwd") or "")  # where it ran: a work copy of its own, or the chat's folder

    # a work copy outside the ticked folders (13 Oct: 93 quiet commits in one went unstamped, so its finished task read
    # as pushed): git is asked in the ticked repo it belongs to, about its branch, never in the copy itself
    copy = chat_place.outside_copy(home, e.get("cwd"), cwd) if cwd and not flags.ticked(cwd, "chat-tracking") else None
    at, head = (copy[0][1], f"refs/heads/{copy[1]}") if copy else (cwd, "HEAD")

    def git(*a: str) -> str:
        return reads.run_captured([flags.program("git"), "-C", at, *a], "chat-tracking", timeout=3).stdout.strip()

    # a cloud step's commits come whole, and git here isn't asked about them: they may not be fetched yet
    full: dict[str, str] = {sha[:12]: sha for sha, _, _ in given} if given is not None else {}
    readable = given is None and bool(cwd) and (bool(copy) or flags.ticked(cwd, "chat-tracking"))
    # git printed no commit: the one read back (here below, or by the cloud hook) may be one stamped before
    quiet = e.get("quiet") is True if given is not None else not got
    if not got and readable:
        # a quiet commit (-q, an amend) says nothing: the commit git just made there, if it's that fresh
        import time

        last = git("log", "-1", "--format=%H%x09%h%x09%ct%x09%s", head)  # not a shortcut: subject shown, never matched
        long, h, ct, subj = (last.split("\t", 3) + ["", "", "", ""])[:4]  # the full sha is the id
        if h and ct.isdigit() and time.time() - int(ct) < 120:
            got = [(h, subj[:120], copy[1] if copy else git("symbolic-ref", "--short", "-q", "HEAD"))]
            full[h] = long
    elif got and readable:
        # each one's full sha, from git where it ran: a short one can match another commit later
        shas = git("rev-parse", "--verify", "-q", *[f"{h}^{{commit}}" for h, _, _ in got]).splitlines()
        if len(shas) == len(got):
            full = {h: x for (h, _, _), x in zip(got, shas)}
    tasks = chat_marks.session_tasks(home, sid)
    if not got or not (tasks or waiting):
        return None
    task, mid = (None, None) if waiting else tasks[-1]
    try:
        w = copy[0] if copy else chat_place.where(cwd, home)
    except Exception:  # the stamp is still written, without its repo
        agentio.trace("session_event commit where")
        w = None
    # a subagent's commit (Claude Code's agent_id) takes only its branch's thread: the hook hears it under the chat's
    # session id, but nothing ties a subagent to the task the chat is on (15 Oct: #64's commit, made by an agent on
    # its own branch, was filed under the coordinator's task). None for each branch that names no thread
    own = {br: branch_thread(home, w, br) for br in {br for _, _, br in got}} if e.get("agent_id") else None
    # made while the chat's task is finished, on a branch linked to a thread by its ID: that thread's, as an agent's is
    # (29 Oct: one command committed a thread's work on its branch, then named a finished task; the commit waited, and
    # the task named next took it and the branch's link). The link only: stamps naming the finished task are new work
    linked = {br: linked_thread(w, br) for br in {br for _, _, br in got}} if waiting and own is None else {}
    carry: dict[str, str] = {}
    amends: dict[str, str] = {}  # each amend's sha: the commit it replaced, by the branch's reflog
    try:
        for br in {br for _, _, br in got if br} if readable else ():  # git only where it may run (rule 1)
            ops, was = carried(str(at), br, [full.get(h, h) for h, _, b in got if b == br])
            carry.update(ops)
            amends.update(was)
    except Exception:  # read as the session's own, as before
        agentio.trace("session_event commit carried")
    import datetime

    stored: list[tuple[str | None, str | None]] = []  # (branch, thread id) of each commit, as stamped
    stamped: list[tuple[str, str | None, str | None]] = []  # (short sha, task, thread id) of each, for the line
    logged: list[Logged] = []  # each as its thread's log gets it (log_commits)
    by_ask: dict[str, threadlog.Event] = {}  # each commit's asks, for a typed thread (commit_asks.fields)
    changed: dict[str, Changed] = {}  # and what it changed, for a pass to be carried to it (check_runs.carry)
    with open(os.path.join(home, "commit-marks.jsonl"), "a") as fh:
        for h, subj, br in got:
            t, i = (own.get(br) or (None, None)) if own is not None else linked.get(br) or (task, mid)
            sha = full.get(h, h)
            by_ask[sha], did = asks_of(home, i, sid, str(at) if readable else None, sha, sha in carry)
            changed.update({sha: did} if did else {})
            stored.append((br, i))
            stamped.append((h, t, i))
            logged.append((i, full.get(h, h), subj, br, w[0]["key"] if w else None))
            fh.write(
                json.dumps(
                    {
                        "sha": full.get(h, h),
                        "subject": subj,
                        "sid": sid,
                        # made under a finished task: no task's until the chat names one (claim_waiting); after_id:
                        # that finished task's thread, which never claims it back. A subagent's on a branch that
                        # names no thread: no thread, now or later
                        **(
                            {"task": t}
                            if t
                            else {"no_thread": True}
                            if own is not None
                            else {
                                "waiting": True,
                                "after": waiting,
                                **({"after_id": tasks[-1][1]} if tasks and tasks[-1][1] else {}),
                            }
                        ),
                        **({"id": i} if i else {}),
                        # a subagent's commit: which agent made it (agentwork reads its work from git, by this ID)
                        **({"agent": str(e["agent_id"])} if own is not None else {}),
                        "at": datetime.datetime.now().isoformat(timespec="seconds"),
                        "cwd": cwd,
                        **({"branch": br} if br else {}),
                        **({"repo": w[0]["key"]} if w else {}),
                        # the task's steps still open when it was made, but the commit itself: a commit made before
                        # the task was finished, which the row says (one task, one commit, made once)
                        **({"open": len(left)} if left else {}),
                        # another commit's work brought here (a cherry-pick, a rebase), as git's reflog names it: made
                        # by this chat, but never proof the branch is this task's (12 Oct, PR #40)
                        **({"carried": carry[full.get(h, h)]} if full.get(h, h) in carry else {}),
                        **by_ask[sha],
                    }
                )
                + "\n"
            )
    store_commits(home, stored, w[0]["key"] if w else None)
    # by the agent this event is from; a subagent's says which one made it
    more: threadlog.Event = {"agent": maybe_text(e.get("agent_id"))}
    log_commits(
        home, sid, agents.of(e), logged, more, again=quiet, by_ask=by_ask, changed=changed, rerun=rerun, amends=amends
    )
    say_linked(stamped)
    if waiting:  # the commits left waiting for the task named next
        return [(h, subj) for h, subj, br in got if not linked.get(br)]
    if not task or own is not None:  # a subagent's branch keeps the list it has (branch_made)
        return [(h, subj) for h, subj, _ in got]
    try:
        branch_to_task(
            home,
            cwd,
            mid,
            shas=[h for h, _, _ in got],
            w=w,
            carried_shas={h for h, _, _ in got if full.get(h, h) in carry},
        )
    except Exception:  # the stamp stands; the branch keeps the list it had
        agentio.trace("session_event commit branch")
    return [(h, subj) for h, subj, _ in got]


def asks_of(home: str, tid: str | None, sid: str, folder: str | None, sha: str, carried: bool) -> Asks:
    """(the asks a commit stamped for thread tid changed, kept in its stamp and its log line; what it changed, for a
    pass to be carried to it), as commit_asks.fields gives them; ({}, None) for a thread that isn't typed, and when
    git or the log can't say: the commit is then stamped as any other."""
    import commit_asks

    try:
        return commit_asks.fields(home, tid, sid, folder, sha, carried)
    except Exception:  # the stamp still stands, naming no ask
        agentio.trace("session_event commit asks")
        return {}, None


def log_commits(
    home: str,
    sid: str,
    who: str,
    made: list[Logged],
    more: threadlog.Event,
    again: bool = False,
    by_ask: dict[str, threadlog.Event] | None = None,
    changed: dict[str, Changed] | None = None,
    rerun: list[tuple[str, str, int]] | None = None,
    amends: dict[str, str] | None = None,
) -> None:
    """Each commit just stamped with a thread, as a `commit` line of that thread's own log (threadlog), by its sha,
    made by the agent who (its name in kinds.AGENTS). One stamped with no thread (waiting for one, or a subagent's
    on a branch of none) writes none. more: what only its writer knows (the subagent that made it; that it was
    claimed). Each line is written from the stamp in hand. again: the commit wasn't printed by git but read back as
    the last one made (a commit command that made nothing, run once the chat had moved on, stamps the last commit
    again), or is a waiting one a task claims, so it may have been stamped before for another thread: only then are the stamps read (all of
    commit-marks.jsonl), and that thread's log gets a `commit` line saying it's that thread's no longer (taken), by
    the same sha. by_ask: each commit's asks, by its sha, for a typed thread (asks_of). A typed thread's commit line
    missed before is written first (commit_asks.made_good), and after its own line a dirty pass that stands for it is
    carried to it (check_runs.carry; changed: what each commit changed, by its sha, none for a claimed one, made
    before), and each (thread, check, result line) whose pass carry didn't carry to the commit it ran before is
    added to rerun, when given. amends: each amend's sha, the commit it replaced (carried), written as its line's
    copy_of, so the thread reads it as the same commit under a new ID, as a rebase's copy. Each thread a line was written for has its three files written again from its log (threadfiles.write,
    which leaves a thread that isn't typed alone)."""
    made = [m for m in made if m[0]]
    if not made:
        return
    import check_runs, commit_asks, threadfiles, threadlog

    # each one's stamps, the one just written last
    before = _stamps_of(home, [sha for _, sha, _, _, _ in made]) if again else {}
    wrote = {str(m[0]): [sha for tid, sha, _, _, _ in made if tid == m[0]] for m in made}
    told: list[tuple[str, str, int]] = []
    for thread, shas in wrote.items():
        commit_asks.made_good(home, thread, shas)
    for tid, sha, subject, branch, repo in made:
        e: threadlog.Event = {
            "by": threadlog.agent(who),
            "kind": "commit",
            "sha": sha,
            "subject": subject,
            "sid": sid,
            "branch": branch,
            "repo": repo,
        }
        e.update(more)
        e.update((by_ask or {}).get(sha, {}))
        if (amends or {}).get(sha):
            e["copy_of"] = (amends or {})[sha]
        threadlog.note(home, tid, e)
        told += [(str(tid), c, n) for c, n in check_runs.carry(home, tid, sha, (changed or {}).get(sha))]
        was = [t for t in (chat_marks.thread_of(m.get("id")) for m in before.get(sha, [])[:-1]) if t]
        if was and was[-1] != tid:
            taken: threadlog.Event = {"by": threadlog.agent(who), "kind": "commit", "sha": sha, "taken": True}
            threadlog.note(home, was[-1], {**taken, "sid": sid})
            wrote.setdefault(was[-1], [])
    for thread in wrote:
        threadfiles.write(home, thread)
    if rerun is not None:
        rerun += told


def say_linked(stamped: list[tuple[str, str | None, str | None]]) -> None:
    """The line for the commits just stamped with a thread ((short sha, task, thread id) each): one moment a thread.
    A commit stamped with no thread (waiting for one, or a subagent's on a branch of none) says nothing."""
    filed: dict[str, tuple[str, list[str]]] = {}
    for h, t, i in stamped:
        if i and t:
            filed.setdefault(i, (t, []))[1].append(h[:7])
    for i, (t, shas) in filed.items():
        what = f"commit {shas[0]}" if len(shas) == 1 else f"{len(shas)} commits"
        shabash_line.say(f"Linked {what} to {thread_name(i, t)}")


def thread_name(tid: str, task: str) -> str:
    """A thread as the line names it: its short name, else the task name it was stamped with."""
    import checklist

    c = checklist.by_id(tid)
    return str((c.get("short") if c else None) or task)


def claim_waiting(home: str, sid: str) -> list[str]:
    """The commits this chat made under a finished task (stamped waiting), stamped again with the task it has named
    since, by its id, and their branch linked to it (branch_to_task). Called when the chat names a task. -> the shas.
    A commit stamped by a task before, or waiting on the task the chat is still on, is left."""
    tasks = chat_marks.session_tasks(home, sid)
    if not tasks:
        return []
    task, mid = tasks[-1]
    import bgjobs

    try:  # every stamp, the waiting ones too: jsonl() keeps only those with a task, which is what its readers count
        with own.open_text(os.path.join(home, "commit-marks.jsonl")) as fh:
            marks = [m for m in bgjobs.records(fh) if m.get("sid") == sid and m.get("sha")]
    except OSError:  # no commit stamped yet
        return []
    owned = {m["sha"] for m in marks if m.get("task")}
    waiting = [
        m
        for m in marks
        if m.get("waiting")
        and m["sha"] not in owned
        and not (mid and chat_marks.thread_of(m.get("after_id")) == mid)
        and not (not m.get("after_id") and m.get("after") == task)  # stamped before stamps kept the task's id
    ]
    if not waiting:
        return []
    import datetime

    at = datetime.datetime.now().isoformat(timespec="seconds")
    by_ask: dict[str, threadlog.Event] = {}
    with open(os.path.join(home, "commit-marks.jsonl"), "a") as fh:
        for m in waiting:
            keep = {k: m[k] for k in ("sha", "subject", "cwd", "branch", "repo") if m.get(k)}
            cwd = maybe_text(m.get("cwd"))
            asks, _ = asks_of(  # a commit made before it's claimed: no pass is carried to it
                home,
                mid,
                sid,
                cwd if flags.ticked(cwd, "chat-tracking") else None,
                text(m["sha"]),
                bool(m.get("carried")),
            )
            by_ask[text(m["sha"])] = asks
            stamp = {**keep, "sid": sid, "task": task, **({"id": mid} if mid else {}), "at": at, **asks}
            fh.write(json.dumps(stamp) + "\n")
    claimed: list[Logged] = [
        (mid, text(m.get("sha")), text(m.get("subject")), maybe_text(m.get("branch")), maybe_text(m.get("repo")))
        for m in waiting
    ]
    # no event here: the hook's own agent. A waiting commit may have been stamped for another thread by another
    # chat since, so the stamps are read (all of commit-marks.jsonl; a claim is rare) and that thread's log says so
    log_commits(home, sid, agentio.caller(), claimed, {"claimed": True}, again=True, by_ask=by_ask)
    for m in waiting:
        try:
            branch_to_task(home, maybe_text(m.get("cwd")), mid, shas=[text(m.get("sha"))])
        except Exception:  # the stamp stands; the branch keeps the list it had
            agentio.trace("session_event claim branch")
    return [text(m.get("sha")) for m in waiting]


def stamp_pr(home: str, sid: str, e: Event) -> list[PrStamp] | None:
    """Each PR gh just opened, stamped with its thread, its number and link, the branch it's from (--head, else the
    branch checked out where gh ran; GitHub's own answer, pr_head, when the shell fills that in or the creates and links
    don't pair up) and the repo's key, in ~/.shabash/pr-marks.jsonl: the PR is matched to its thread
    by these ids later, not by its title or when it was opened (Robin, 13 Oct). Its thread is the one its description
    carries (threadid.pr_line; Robin, 20 Oct), else its branch's: the one the
    branch is linked to, else the one its stamped commits were made under (13 Oct: two PRs opened in one command were
    stamped as one, under the task the chat had moved on to). A branch that says neither gets no thread, never the
    task the chat is on (Robin, 15 Oct: #83, a branch of its own, was filed under the PR the chat was testing; the
    row finds its thread by its branch instead). The `gh pr create`s and the PR links gh printed pair up in order when
    there are as many of each. A PR whose branch GitHub can't say gets no stamp. The stamps, or None."""
    cmd = tool_call.shell(tool_call.command(e))
    creates, urls = list(tool_call.PR_CMD.finditer(cmd)), tool_call.PR_URL.findall(tool_call.reply(e))
    tasks = chat_marks.session_tasks(home, sid) if sid else []
    if not creates or not urls or not tasks:
        return None
    import datetime

    said = tool_call.pr_ids(tool_call.command(e), len(creates))
    # each create pairs with the link it printed, in order, only when there are as many of each: a loop's one
    # `gh pr create` prints a link a turn (7 Nov: #635 had no stamp, #634 its branch as `$b`), so then each link's
    # branch is GitHub's own answer for that PR
    paired = len(creates) == len(urls)
    import time
    from mergegate import GH_SECONDS  # the hooks' one wait on GitHub

    # every read shares one deadline inside the hook's own time (5 s): a loop of slow reads leaves the rest unread
    # for the app to file, never a hook Claude Code stops before it stamps any (the review of #653)
    deadline = time.monotonic() + GH_SECONDS
    out: list[PrStamp] = []
    for i, url in enumerate(urls):
        m = creates[i] if paired else creates[0]
        carried = said[i] if paired else None
        d = tool_call.ran_in(cmd, m, e.get("cwd") or "") or e.get("cwd") or ""
        # gh run in a work copy outside the ticked folders: its repo and branch from the ticked repo it belongs to
        # (13 Oct: #72's stamp had no branch, so its thread never met its PR)
        copy = chat_place.outside_copy(home, e.get("cwd"), d) if d and not flags.ticked(d, "chat-tracking") else None
        w = copy[0] if copy else chat_place.where(d, home)
        branch = tool_call.pr_branch(cmd, m, w) if paired else None
        if not paired or tool_call.expanded(branch):
            got = pr_head(url, d, deadline)
            if not got:
                continue  # unread: no stamp, so the app files it by GitHub's head once it lists it (review.stamp_by_branch)
            # its branch and the ID its own description carries, from GitHub, when the command can't pair them
            branch, carried = got[0], carried or got[1]
        # written by whoever opened it, the carried ID wins over the branch's link when it's one of the repo's threads
        # (Robin, 20 Oct: #147 was stamped with the task its chat had left when the branch was made)
        t = (
            next((x for x in w[0].get("threads") or [] if isinstance(x, dict) and x.get("id") == carried), None)
            if w and carried
            else None
        )
        mine = (
            (str(t.get("name") or carried), str(carried))
            if t
            else branch_thread(home, w, branch) or chat_pr_thread(home, sid, w, branch)
        )
        number = int(url.rsplit("/", 1)[1])
        rec: PrStamp = {
            "number": number,
            "url": url,
            "sid": sid,
            "how": "opened",  # seen opening: a sure stamp (prmarks.HOWS)
        }
        if mine:
            rec["task"], rec["id"] = mine
        else:
            rec["no_thread"] = True
        if branch:
            rec["branch"] = branch
        if w:
            rec["repo"] = w[0]["key"]
        rec["at"] = datetime.datetime.now().isoformat(timespec="seconds")
        rec["cwd"] = d
        out.append(rec)
        if mine:  # where it goes as its command named it (--base); a link that doesn't pair can't say
            base = tool_call.pr_base(cmd, m) if paired else None
            shabash_line.say(pr_line(number, thread_name(mine[1], mine[0]), w, mine[1], base))
    import prmarks, threadstore

    import threadlog

    prmarks.stamp(out, home, by=threadlog.agent(agents.of(e)))

    for r in out:  # each thread's PR, in the store by its ID
        if tid := r.get("id"):
            threadstore.pr_opened(home, tid, r["number"])
    return out


def pr_line(number: int, name: str, w: Place | None, tid: str, base: str | None) -> str:
    """The line for a PR stamped with its thread: where it goes, as its command named it."""
    import checklist

    if base and w and base == checklist.chat_branch(w[0]["key"], tid):
        return f"Linked PR #{number} to {name}, into this chat's branch"
    return f"Linked PR #{number} to {name}, into {base}" if base else f"Linked PR #{number} to {name}"


def pr_head(url: str, cwd: str, deadline: float) -> tuple[str, str | None] | None:
    """(the branch GitHub says the PR at url is from, the thread ID its description carries or None), through the
    person's own gh, or None when it can't say by deadline (mergestage.gh_read says why, kept in the hook's trace), and
    with GitHub off, which is the person's choice and no trouble to keep."""
    import mergegate, mergestage, threadid

    if not mergegate.asks_github(flags.home()):
        return None
    gh = mergegate.gh_path(flags.home())
    if not gh:
        out, why = None, "gh isn't saved in Setup"
    else:
        out, why = mergestage.gh_read(gh, ["pr", "view", url, "--json", "headRefName,body"], cwd, deadline)
    try:
        pr = json.loads(out or "")
    except ValueError:  # nothing read, or not GitHub's JSON: as unread
        pr, why = None, why or "gh's answer wasn't JSON"
    head = str(pr.get("headRefName") or "") if isinstance(pr, dict) else ""
    if not head:
        agentio.trace(f"pr head unread for {url}: {why or 'no branch in the answer'}")
        return None
    return head, threadid.in_pr(pr.get("body")) if isinstance(pr, dict) else None


def chat_pr_thread(home: str, sid: str, w: Place | None, branch: str | None) -> tuple[str, str] | None:
    """(task, thread id) of the thread that opens a chat's own branch's PR: the chat's current task, while its list is
    open and it has no PR of its own, so the PR is that thread's and its merge finishes it (Robin, 11 Nov: "The
    session's Docs and drawer work lands on main" read "No PR yet" after #780 merged). None for a branch that isn't a
    chat's, or once the chat's task is finished, has its own PR or has a branch of its own: the PR is then the chat's
    alone, as before."""
    import checklist, prmarks

    if not w or not checklist.is_chat_branch(w[0]["key"], branch):
        return None
    now = chat_marks.current_task(home, sid)
    tid = chat_marks.thread_of(now[1]) if now else None
    if not now or not tid or chat_marks.finished_here(now[1]) or tid in prmarks.by_thread(home):
        return None
    import threadid

    # each branch's thread by its ID as it is now, as the session gate reads the same map
    if tid in {threadid.resolve(o) for o in checklist.threads_of_branches(w[0]["key"]).values()}:
        return None  # a thread with a branch of its own lands by its own PR into the chat's branch, never this one
    return (now[0], tid)


def linked_thread(w: Place | None, branch: str | None) -> tuple[str, str] | None:
    """(task, thread id) of the thread a branch's list is linked to in the checklist index, or None."""
    if not w or not branch:
        return None
    import checklist

    known = {t.get("id") for t in w[0].get("threads") or [] if isinstance(t, dict)}
    tid = chat_marks.thread_of(checklist.thread_of_branch(w[0]["key"], branch, known))
    if not tid:
        return None
    t = next((t for t in w[0].get("threads") or [] if isinstance(t, dict) and t.get("id") == tid), None)
    return (str((t["name"] if t else None) or tid), tid)


def branch_thread(home: str, w: Place | None, branch: str | None) -> tuple[str, str] | None:
    """(task, thread id) a branch belongs to: the thread its list is linked to in the checklist index (linked_thread),
    else the one its newest stamped commit (commit-marks.jsonl, by branch and repo) was made under. None when neither
    says, or when that thread's list is put away in done/: a merged thread takes no new PR or commit (30 Oct: a PR
    with no ID line from a merged thread's branch was filed under that thread)."""
    if not w or not branch:
        return None
    got = linked_thread(w, branch)
    if not got:
        stamps = [
            m
            for m in chat_marks.jsonl(os.path.join(home, "commit-marks.jsonl"))
            if m.get("branch") == branch and m.get("repo") == w[0]["key"] and m.get("id") and m.get("task")
        ]
        # the branch's stamps, when they name one thread; two threads' commits name none (its row asks), never the
        # newest
        ids = {chat_marks.thread_of(m["id"]) for m in stamps if not m.get("carried")}
        got = (
            (str(stamps[-1]["task"]), str(chat_marks.thread_of(stamps[-1]["id"]))) if stamps and len(ids) == 1 else None
        )
    import checklist

    c = checklist.find(w[0]["key"], thread=got[1]) if got else None
    return None if c and c["archived"] else got


def branch_made(home: str, sid: str, e: Event) -> None:
    """A branch the chat just made (a git command, or Claude Code's EnterWorktree) takes its current task's list at
    once (branch_to_task), before any commit, when the task holds no other branch (holds_branch): else Shabash read the new work copy's branch as work of no thread, wrote
    it a draft list of its own after a sort, and the branch's row took the chat with the wrong list, so /thread found
    no row for its thread (10 Oct). Not a branch a subagent made: the hook hears it under the chat's session id, but
    nothing ties a subagent to the task the chat is on (13 Oct: an agent sent to fix the list index made its own branch,
    and the chat's task, on another branch, was told its work was there). Claude Code says which by `agent_id`, set
    only inside a subagent; such a branch takes a list from its commits' stamps instead."""
    if e.get("agent_id"):
        return
    made = tool_call.new_branch_dir(tool_call.command(e), e.get("cwd") or "")
    if e.get("tool_name") == "EnterWorktree":  # Claude Code's own work copy: its answer names the folder and branch
        r = e.get("tool_response")
        r = r if isinstance(r, dict) else {}
        made = (
            (str(r["worktreePath"]), str(r["worktreeBranch"]))
            if r.get("worktreePath") and r.get("worktreeBranch")
            else None
        )
    tasks = chat_marks.session_tasks(home, sid) if made and sid else []
    w = (
        chat_place.place_or_copy(made[0], e.get("cwd"), home)
        if made and tasks and chat_place._is_folder(made[0])
        else None
    )
    if made and w and w[2] == made[1]:  # the folder is on the branch the command named: git made it
        branch_to_task(home, made[0], tasks[-1][1], fresh=True, w=w)


# what git's reflog calls an update that brings another commit's work onto a branch, rather than this chat's own:
# git's own names for its operations (a fixed vocabulary it writes before the ":"), never a commit's message
CARRIED_OPS = ("cherry-pick", "commit (cherry-pick)", "rebase", "pull", "branch", "reset")


def carried(at: str, branch: str, shas: list[str]) -> tuple[dict[str, str], dict[str, str]]:
    """({sha: git's name for how it came} for those of these commits that carry another commit's work onto the branch,
    by the branch's reflog: a cherry-pick, a rebase, or an amend of one (12 Oct: a chat on one task cherry-picked
    another thread's commit onto a new branch, finished it with `git commit --amend`, and its stamp linked the branch
    to the chat's task, so that PR's merge put the chat's list away with two steps open). A commit the reflog doesn't
    list (reflogs off) is read as the chat's own, as before; {sha: the commit it replaced} for each that is an amend,
    the reflog's entry before it, never the command's words). One git call."""

    argv = [
        flags.program("git"),
        "-C",
        at,
        "reflog",
        "show",
        "--format=%H%x09%gs",
        "-n",
        "50",
        f"refs/heads/{branch}",
        "--",
    ]
    log = reads.run_captured(argv, "chat-tracking", timeout=3).stdout.splitlines()  # recorded, then run (reads.py)
    rows = [(x.split("\t", 1) + [""])[:2] for x in log]
    out, amends = {}, {}
    for sha in shas:
        i = next((i for i, (h, _) in enumerate(rows) if sha and h.startswith(sha)), None)
        if i is not None and i + 1 < len(rows) and rows[i][1].startswith("commit (amend):") and rows[i + 1][0]:
            amends[sha] = rows[i + 1][0]
        while i is not None and i < len(rows) and rows[i][1].startswith("commit (amend):"):
            i += 1  # an amend carries whatever the commit it replaced carried
        op = rows[i][1].split(":", 1)[0] if i is not None and i < len(rows) else ""
        if op.startswith(CARRIED_OPS):
            out[sha] = op
    return out, amends


def _own_commits(w: Place, merges: bool = True) -> list[str] | None:
    """The branch's own commits (those its default branch doesn't have), newest first, at most
    levers.BRANCH_COMMITS_READ_MAX; merge commits left out when merges is False. None when it can't be told (no
    branch, folder or default branch known, or git didn't answer)."""
    p, root, branch, _ = w
    default = (p.get("git") or {}).get("default")
    if not branch or not default or not root:
        return None

    argv = [
        flags.program("git"),
        "-C",
        root,
        "rev-list",
        "--ignore-missing",
        "-n",
        str(levers.BRANCH_COMMITS_READ_MAX),
        *([] if merges else ["--no-merges"]),
        f"refs/heads/{branch}",
        "--not",
        f"refs/heads/{default}",
        f"refs/remotes/origin/{default}",
        "--",
    ]
    r = reads.run_captured(argv, "chat-tracking", timeout=3)  # recorded, then run (reads.py)
    return r.stdout.split() if r.returncode == 0 else None


def _stamps_of(home: str, shas: list[str]) -> dict[str, list[dict[str, object]]]:
    """{sha: its stamps (commit-marks.jsonl)} for these commits, matched by full sha against the stamps."""
    by7: dict[str, list[tuple[str, dict[str, object]]]] = {}  # each stamp with the sha it was read with
    for m in chat_marks.jsonl(os.path.join(home, "commit-marks.jsonl")):
        if isinstance(sha := m.get("sha"), str) and len(sha) >= 7:
            by7.setdefault(sha[:7], []).append((sha, m))
    return {c: [m for sha, m in by7.get(c[:7], []) if c.startswith(sha)] for c in shas}


def others_work(home: str, w: Place, tid: str) -> bool:
    """Whether the branch's own commits (those its default branch doesn't have) show it's another thread's work: one is
    stamped for another thread, or carried here (CARRIED_OPS), and none is stamped as this thread's own. Matched by
    full sha against the stamps, never by message. False when nothing says (no commits of its own yet, none stamped,
    no default branch known): a branch the chat just made is its task's until its commits say otherwise. The check
    before a branch is linked to a chat's task because the chat made it or is on it."""
    ahead = _own_commits(w)
    if not ahead:
        return False
    other = False
    for ms in _stamps_of(home, ahead).values():
        for m in ms:
            if not m.get("carried") and chat_marks.thread_of(m.get("id")) == tid:
                return False  # a commit of this thread's own: the branch is its
            other = True
    return other


def two_threads(home: str, w: Place) -> list[str]:
    """The threads whose own work the branch's commits are, when more than one: commits stamped with two threads' IDs,
    merges of the default branch and carried commits (a cherry-pick, a rebase) left out. Such a branch is linked to
    neither; its row asks which thread, never one picked (Robin, 20 Oct: "what if multiple commits have different
    IDs"). [] for one thread or none, or when git can't say."""
    ahead = _own_commits(w, merges=False)
    # made on this branch: a branch made from another feature branch (stacked PRs) lists that branch's commits as its
    # own too, and they were stamped on it. A stamp from before stamps kept their branch counts
    ids = {
        str(chat_marks.thread_of(m.get("id")))
        for ms in _stamps_of(home, ahead or []).values()
        for m in ms
        if not m.get("carried") and chat_marks.thread_of(m.get("id")) and m.get("branch") in (None, w[2])
    }
    return sorted(ids) if len(ids) > 1 else []


def branch_to_task(
    home: str,
    cwd: str | None,
    mid: str | None,
    fresh: bool = False,
    shas: list[str] | None = None,
    w: Place | None = None,
    carried_shas: set[str] | frozenset[str] = frozenset(),
) -> None:
    """The branch a commit was made on takes the list of the task it was stamped with, when the branch has no list or
    only Shabash's own draft: the stamp is the one sure link from a branch to its task. A chat that started in one
    folder and made its commits in a work copy of its own never had a prompt there under that task, so the branch kept
    a draft Shabash seeded, and the merged PR read "Your turn, 1 of 5" from it while the task's own list was all ticked
    (PR #2, 9 Oct). A list Claude wrote for the branch stays: a later commit for another task (a merge of main) never
    moves it, unless no commit on the branch is that list's thread's own and one is this one's (others_work): then
    the link came only from the chat being on the branch under the other task, and this commit moves it (20 Oct, #147).
    fresh: git has just made the branch (branch_made), so a list filed under its name is an older branch's of
    that name, deleted since, and the new one takes its chat's task (11 Oct: a deleted branch's link was left behind).
    shas: the commits stamped; when every one is a merge (a merge of main finished with `git commit`), no link is made:
    it carries main's work, not the task's, and the session's latest task may be another branch's (PR #4's review).
    w: where(cwd), when the caller has it already. carried_shas: those of shas that bring another commit's work here (a
    cherry-pick, a rebase; commit_stamps.carried): never a link, and a link to this task's list the branch got only by
    the chat making it is taken back once no commit on it is stamped as this task's own (12 Oct, PR #40). A branch
    made fresh is linked only while its commits don't show it's another thread's (others_work). In every case a branch
    is linked only to a task that holds no other branch (holds_branch; Robin, 29 Oct): for one that does, the commit's
    stamp stands and the branch stays unlinked, and a fresh branch's link left under its name by a deleted one goes."""
    w = w or chat_place.where(cwd, home)
    if not w:
        return
    p, _root, branch, on_main = w
    if not branch or on_main:
        return
    import checklist

    tid = chat_marks.thread_of(mid)
    mine = chat_marks.thread_list(p["key"], tid)
    if not tid or not mine or mine["seeded"]:
        return
    if shas and all(h in carried_shas for h in shas):
        if others_work(home, w, tid):
            checklist.unregister_branch(p["key"], branch, mine["path"])
        return
    have = checklist.find(p["key"], branch=branch)
    if not fresh and two_threads(home, w):  # two threads' work on one branch: linked to neither, asked on its row
        if have and not have["seeded"]:
            checklist.unregister_branch(p["key"], branch, have["path"])
        return
    was = checklist.thread_of_branch(p["key"], branch) if have and not have["seeded"] and not fresh else None
    # linked to another thread's list only because a chat was on the branch under that task (20 Oct: #147's branch was
    # made 4 s before its chat named its new task), and no commit on it is that thread's: its commits say whose it is
    stale = bool(was and was != tid and have and have["path"] != mine["path"] and others_work(home, w, was))
    if have and not have["seeded"] and not fresh and not stale:
        return
    if shas and all(h in carried_shas or merge_commit(_root, h) for h in shas):
        return
    if fresh and others_work(home, w, tid):
        return  # made at another thread's commit: its commits say whose it is, not the chat that made it
    # a commit only, never a branch just made: the commit is what shows where the thread's work lands
    unmade = None if fresh else takes_unmade(home, w, tid, mine)
    if unmade:
        # its one branch name was never made (Robin, 14 Nov): this branch, its first commit's, is its branch now
        checklist.unregister_branch(p["key"], unmade, mine["path"])
    if holds_branch(p["key"], tid, branch):
        # the thread has its one branch already (Robin, 29 Oct): a second one is never linked to it. A branch git just
        # made under a deleted one's name drops the link left under that name: it isn't that thread's branch
        if fresh and have and not have["seeded"] and have["path"] != mine["path"]:
            checklist.unregister_branch(p["key"], branch, have["path"])
        return
    if stale and have:
        checklist.unregister_branch(p["key"], branch, have["path"])
    checklist.register(p["key"], mine["path"], branch=branch)


def takes_unmade(home: str, w: Place, tid: str | None, mine: ListFile | None) -> str | None:
    """The never-made name (chat_branch.never_made) a commit on this branch takes the thread's link from, when the
    linker (branch_to_task) will link it: the branch isn't the default or a chat's own, is linked to no list, holds no
    two threads' work, and the thread's list is its own, not Shabash's draft. threadgate lets the commit go on the same
    test, so a commit it lets through on another branch is one this links (the review: a gate that passed where the
    linker then declined left the thread's work outside its branch for good). None otherwise."""
    import chat_branch, chat_place, checklist

    p, root, branch, on_main = w
    if not tid or not branch or on_main or not mine or mine.get("seeded"):
        return None
    if branch == chat_place.default_of(p) or checklist.is_chat_branch(p["key"], branch):
        return None
    if checklist.find(p["key"], branch=branch) or two_threads(home, w):
        return None
    return chat_branch.never_made(home, root, p["key"], tid, branch)


def holds_branch(key: str, tid: str | None, but: str | None = None) -> bool:
    """Whether the thread is linked to a branch other than but already: a thread is linked to at most one branch, at its
    first event (Robin, 29 Oct: every thread gets a new branch of its own), so no later one is linked to it."""
    import checklist

    return any(b != but for b in checklist.branches_of_thread(key, tid))


def merge_commit(root: str, sha: str) -> bool:
    """Whether a commit has a second parent: one git call, made only when a branch is about to be linked."""
    argv = [flags.program("git"), "-C", root, "rev-parse", "-q", "--verify", f"{sha}^2"]
    r = reads.run_captured(argv, "chat-tracking", timeout=3)
    return r.returncode == 0
