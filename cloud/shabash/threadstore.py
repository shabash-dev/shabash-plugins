"""Which session holds which tasks, by ID, written by the hooks as it happens.

A chat holds many threads, and each thread is in one chat. A row, /thread and Open session find a thread's
chat here in one lookup, never by waiting for a refresh to read every transcript. A chat's own branch and the
threads carried on it are chatbranches.py's, in each company's sessions.json.

  ~/.shabash/threadstore.jsonl  each change the hooks saw, a line each, in order (_apply)
  ~/.shabash/threadstore.json   what the changes are added to: the store as it was before there were any
    {"sessions": {chat id: {"threads": [thread ids, in the order the chat took them up to work on],
                            "filed": [thread ids it filed for later, never worked on here],
                            "branches": [the git branches its turns ran on, first seen first]}},
     "threads":  {thread id: {"session": the chat it's in now, the last to take it up (a thread continued in a new chat
                                         moves to it),
                              "branch": the branch its commits are on, "repo": the repo it's in (the key of the
                                        folder the commit was made in: a commit in no repo Shabash knows stores none),
                              "pr": its PR's number}}}

  record_taken(home, sid, tid)    a chat took up a thread (a mark with its ID): in the chat's threads, and in that chat
  record_filed(home, sid, tid)    a chat filed a thread for later (a mark that asked it): the thread is that chat's
                                  until a chat takes it up, and never one of the threads it worked on
  ran_on(home, sid, branch)       a chat's turn ran on a branch
  record_commit(home, tid, branch, repo)  a commit of the thread's is on a branch, in a repo
  pr_opened(home, tid, number)    the thread's PR
  has_work(home, tid, made, repo) a commit or a PR is the thread's, or a branch of its is made: something a merge in
                                  that repo can wait on
  read_thread(home, tid)          the thread's entry, {} when it has none
  list_commits(home, tid)         where each commit that's the thread's now was made
  on_branch(home, branch, repo)   the threads whose commits are on a repo's branch, by ID
  read_store(home)                the store; made first from what the hooks kept before it (_replay), once

Whose a commit or PR is, the stamps say (commit-marks.jsonl, prmarks): a claim, or the app filing a PR, changes them
and not the store. So those four answer from the stamps, and the store's branch and PR stand only where no stamp took
them back: an older build's store is the one record of a branch from before stamps had a repo.

It lives in Shabash's own folder, beside marks/, where Claude can't edit it. A change is one line added
(base.append_lines), so two hooks at once never lose each other's and neither waits for the other: the store's
lock would have no limit, and one hook hung with it held would hold up every other chat's. A change the lines
already say isn't written again, so they hold no more than the store itself does, and are never cut. This
build never changes threadstore.json, only makes it when there's none, so making it needs no lock either:
every change since is in the lines. A build from before the lines changes that file and never reads the lines,
and the helper a chat started with it (shabash_mcp) stays open as long as the chat does: a thread the two have
in different chats is settled by its marks (_settle).

Every thread ID is kept as it is now (threadid.resolve_any_id): an old mark can carry a name-made ID, which
the store files under the random one that replaced it.

Standalone (the standard library, own, base, prmarks and threadid), so the hooks carry a copy
(plugin/hooks/threadstore.py, made by mac/build.sh).
"""

from __future__ import annotations

import json, os

import commitmarks  # each commit's stamps, whose last line says whose task it is
import own  # Shabash's own files, never recorded as a read of the person's
from base import append_lines, filter_texts, maybe_text  # one line at a file's end; the text a JSON file has
from base import log_failure  # a failure a step carries on past, in errors.log
import prmarks  # which thread each PR is the work of, by its number
import threadid  # a thread's ID as it is now

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Iterable, Iterator, Mapping, Optional

    from records_session import (
        StoreChat,
        StoreThread,
        ThreadStore,
    )  # the engine's: the hooks' copy has none, read only here

    Place = tuple[Optional[str], Optional[str]]  # a commit's repo, by its key, and its branch
    # a task's commits that are still its own, in the order they were made, and everywhere it ever had one stamped
    Commits = tuple[list[Place], set[Place]]

FILE = "threadstore.json"
LOG = "threadstore.jsonl"


def _path(home: str) -> str:
    return os.path.join(home, FILE)


def _load(home: str) -> ThreadStore | None:
    """Read the store's file as it was kept, or None when there isn't one that can be used.

    It's threadstore.json, and None when there's none yet. A file that doesn't parse (cut off by a full disk) is
    None too: _replay makes it again from the hooks' own records. Each chat and thread is taken in its shape
    (_chat, _thread): an entry of another shape is left out, so the hook reading it on every prompt never stops on
    one.
    """
    try:
        with own.open_text(_path(home)) as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or not isinstance(d.get("sessions"), dict) or not isinstance(d.get("threads"), dict):
        return None
    return {
        "sessions": {k: _chat(v) for k, v in d["sessions"].items() if isinstance(v, dict)},
        "threads": {k: _thread(v) for k, v in d["threads"].items() if isinstance(v, dict)},
    }


def _chat(v: dict[str, object]) -> StoreChat:
    """A chat as kept: each of its lists that is one, of its thread IDs or branches."""
    out: StoreChat = {}
    if isinstance(v.get("threads"), list):
        out["threads"] = filter_texts(v["threads"])
    if isinstance(v.get("filed"), list):
        out["filed"] = filter_texts(v["filed"])
    if isinstance(v.get("branches"), list):
        out["branches"] = filter_texts(v["branches"])
    return out


def _thread(v: dict[str, object]) -> StoreThread:
    """A thread as kept: its chat and branch when text, its PR when a number."""
    out: StoreThread = {}
    session, branch, repo, pr = v.get("session"), v.get("branch"), v.get("repo"), v.get("pr")
    if isinstance(session, str):
        out["session"] = session
    if isinstance(branch, str):
        out["branch"] = branch
    if isinstance(repo, str):
        out["repo"] = repo
    if isinstance(pr, int) and not isinstance(pr, bool):
        out["pr"] = pr
    return out


def _save(home: str, d: ThreadStore) -> None:
    own.replace_through_temp(_path(home), json.dumps(d, sort_keys=True), 0o600, exact_mode=True)


def _session(d: ThreadStore, sid: str) -> StoreChat:
    s = d["sessions"].setdefault(sid, {})
    s.setdefault("threads", [])
    s.setdefault("filed", [])
    s.setdefault("branches", [])
    return s


def _took(d: ThreadStore, sid: str, tid: str) -> None:
    s = _session(d, sid)
    if tid not in s["threads"]:
        s["threads"].append(tid)
    d["threads"].setdefault(tid, {})["session"] = sid


def _filed(d: ThreadStore, sid: str, tid: str) -> None:
    fs = _session(d, sid)["filed"]
    if tid not in fs:
        fs.append(tid)
    d["threads"].setdefault(tid, {}).setdefault("session", sid)  # a chat that takes it up later has it then


def _ran_on(d: ThreadStore, sid: str, branch: str) -> None:
    bs = _session(d, sid)["branches"]
    if branch not in bs:
        bs.append(branch)


def _apply(d: ThreadStore, x: Mapping[str, object]) -> None:
    """Make one recorded change in the store.

    It's made in d, as its function below wrote it, its thread's ID already as it is now. A line of another shape
    changes nothing.
    """
    did, sid, tid = x.get("did"), x.get("sid"), x.get("id")
    if isinstance(sid, str):  # what a chat did
        branch = x.get("branch")
        if did == "ran_on" and isinstance(branch, str):
            _ran_on(d, sid, branch)
        elif isinstance(tid, str) and did in ("took", "filed"):
            (_took if did == "took" else _filed)(d, sid, tid)
        elif isinstance(tid, str) and did == "settled":  # the chat its marks said it's in (_settle)
            d["threads"].setdefault(tid, {})["session"] = sid
    elif isinstance(tid, str):  # what a thread got
        branch, repo, pr = x.get("branch"), x.get("repo"), x.get("pr")
        if did == "committed" and isinstance(branch, str) and isinstance(repo, str):
            _set_branch(d["threads"].setdefault(tid, {}), branch, repo)
        elif did == "pr_opened" and isinstance(pr, int):
            d["threads"].setdefault(tid, {})["pr"] = pr


def _changed(home: str, d: ThreadStore, ids: tuple[str, ...] = ()) -> ThreadStore:
    """Add every change recorded since to a store, in order, and return it.

    The changes are the lines' and the store is d. No file is no change yet; one that can't be read raises. ids:
    only the changes naming one of them, which are all there are to the entries of those chats and threads. Where
    d and the lines each have a thread in another chat, its chat is the one its marks say (_settle).
    """
    was = {t: v["session"] for t, v in d["threads"].items() if "session" in v}
    # what the chats' own lines say of the threads d has in a chat: a settling says what the marks did, not a chat, and
    # leaves the two disagreeing, so each read still checks whether either chat has marked more since (_settle)
    said: ThreadStore = {"sessions": {}, "threads": {}}
    seen: dict[str, tuple[object, object]] = {}  # each thread's settling since a chat last took it up or filed it
    try:
        for x in _whole(os.path.join(home, LOG), ids):
            _apply(d, x)
            tid = str(x.get("id"))
            if tid in was:
                if x.get("did") == "settled":
                    seen[tid] = (x.get("over"), x.get("at"))
                    continue
                _apply(said, x)
                if x.get("did") in ("took", "filed"):
                    seen.pop(tid, None)
    except FileNotFoundError:  # not a shortcut: no change was ever written
        pass
    _settle(
        home,
        d,
        {t: (was[t], v["session"]) for t, v in said["threads"].items() if v.get("session", was[t]) != was[t]},
        seen,
    )
    return d


def _settle(
    home: str, d: ThreadStore, two: dict[str, tuple[str, str]], seen: Mapping[str, tuple[object, object]]
) -> None:
    """Put each task that two records have in different sessions in the one its marks say.

    Each of these threads has its chat in threadstore.json, then in the lines, and goes in the one of the two that
    its marks say (_take), not by which file says it: the helper a chat started before this build stays open as
    long as the chat does, and keeps what it takes up in threadstore.json alone. The last chat to take a thread up
    in both files is one of the two, and each was marked, with the time, before its file was written
    (chat_marks.keep_mark). With a chat's marks gone, the lines stand.

    What they said is a line (`settled`: the chat, the file's chat it was settled over, and how long each of the
    two chats' marks were), so a read after it opens no marks: every thread continued in a new chat since the file
    was made disagrees with the file for good. It's settled again only when something it was settled on has
    changed: a chat took the thread up or filed it in the lines (which clears it, in _changed), the file has it in
    another chat, or either chat has marked more since. That last is the one change a chat can make without
    changing what the read compares: an older build's helper taking up again a thread the file has in its chat
    already, or this build's taking up again one the lines have in its chat (a mark, and no line: _keep), even
    while this read settles. A marks file is only ever added to (keep_mark), so its length, taken before its marks
    are read, says whether it has since. Each chat's marks are read once a call, and only to settle.
    """
    lengths = iter(_lengths(home, [sid for sids in two.values() for sid in sids]))
    stale = {t: (sids, [next(lengths), next(lengths)]) for t, sids in two.items()}
    stale = {t: (sids, at) for t, (sids, at) in stale.items() if seen.get(t) != (sids[0], at)}
    marks = {sid: list(_marks(home, sid)) for sid in {s for sids, _ in stale.values() for s in sids}}
    settled: list[dict[str, object]] = []
    for tid, (sids, at) in stale.items():
        its = [m for sid in sids for m in marks[sid] if m[2] == tid]
        if {m[1] for m in its} == set(sids):
            alone: ThreadStore = {"sessions": {}, "threads": {}}
            _take(alone, its)
            d["threads"][tid]["session"] = alone["threads"][tid]["session"]
        settled.append({"did": "settled", "sid": d["threads"][tid]["session"], "id": tid, "over": sids[0], "at": at})
    try:
        if settled:
            append_lines(os.path.join(home, LOG), settled)
    except OSError:  # not a shortcut: the answer is whole without it, and the next read settles them again
        log_failure("threadstore.settle")


def _lengths(home: str, sids: list[str]) -> list[int]:
    """Return how long each session's file of marks is, or -1 for one that has none.

    One is only ever added to, so a longer one has a mark more. The marks folder is found once (own.folder_fd),
    and each file in it by name: checked one by one, 300 took 20 ms.
    """
    if not sids:
        return []
    try:
        fd = own.folder_fd(home, ["marks"])
    except OSError:  # not a shortcut: no marks folder is no chat's marks
        return [-1] * len(sids)
    try:
        return [_length(fd, sid) for sid in sids]
    finally:
        os.close(fd)


def _length(fd: int, sid: str) -> int:
    try:
        return own.read_stat(sid + ".jsonl", dir_fd=fd, follow_symlinks=False).st_size
    except OSError:  # not a shortcut: no marks file is no marks
        return -1


def _marks(home: str, sid: str) -> Iterator[tuple[int, str, str, bool]]:
    """Yield each of a session's marks that names a task, with its time.

    Each is (when, the chat, the thread's ID as it is now, whether it was only filed), from marks/<chat>.jsonl:
    named by the chat's ID (chat_marks.keep_mark).
    """
    resolve = threadid.load_resolver()
    for m in _lines(os.path.join(home, "marks", sid + ".jsonl")):
        tid, t = m.get("id"), m.get("t")
        if isinstance(tid, str):  # a mark's time, in ms, as keep_mark writes it: a number
            yield (
                int(t) if isinstance(t, (int, float)) else 0,
                sid,
                resolve(tid) or tid,
                bool(m.get("asked")),
            )


def _take(d: ThreadStore, marks: list[tuple[int, str, str, bool]]) -> None:
    """Put each marked task in its session, going through the marks in time order.

    They're _marks', put in d in time order across chats: a thread is in the last chat to take it up, else in the
    first to file it.
    """
    for _, sid, tid, asked in sorted(marks):
        (_filed if asked else _took)(d, sid, tid)


def _keep(home: str, x: dict[str, object]) -> None:
    """Write one change to the store's log, unless the log already says it.

    The change is x, written as a line. Every prompt says its chat's branch, which is new only when the chat
    moves. threadstore.json isn't asked: a hook making it again could leave out what only it said.
    """
    ids = tuple(str(x[k]) for k in ("sid", "id") if k in x)
    d = _changed(home, {"sessions": {}, "threads": {}}, ids)

    def said() -> str:
        return json.dumps([(d["sessions"].get(i), d["threads"].get(i)) for i in ids])

    was = said()
    _apply(d, x)
    if said() != was:
        append_lines(os.path.join(home, LOG), [x])


def record_filed(home: str, sid: str, tid: str) -> None:
    """Record that a session filed a task for later.

    It's that chat's until a chat takes it up, and not one it worked on.
    """
    if sid and tid:
        _keep(home, {"did": "filed", "sid": sid, "id": threadid.resolve_any_id(tid) or tid})


def record_taken(home: str, sid: str, tid: str) -> None:
    """A chat took up a thread: it's in the chat's threads, and the thread is in that chat now."""
    if sid and tid:
        _keep(home, {"did": "took", "sid": sid, "id": threadid.resolve_any_id(tid) or tid})


def ran_on(home: str, sid: str, branch: str | None) -> None:
    """A chat's turn ran on this branch."""
    if sid and branch:
        _keep(home, {"did": "ran_on", "sid": sid, "branch": branch})


def record_commit(home: str, tid: str, branch: str | None, repo: str | None) -> None:
    """Record that a commit of a task's is on a branch, in a repo.

    The repo is its folder's key. A commit in no repo Shabash knows (repo None: a folder not ticked) is no branch
    any merge can wait on, so it stores nothing: a commit in a folder not ticked never holds another repo's chat
    branch out of its default branch.
    """
    if tid and branch and repo:
        _keep(home, {"did": "committed", "id": threadid.resolve_any_id(tid) or tid, "branch": branch, "repo": repo})


def _set_branch(t: StoreThread, branch: str, repo: str) -> None:
    """Set a task's branch and the repo it's in, always together.

    A branch kept with an older commit's repo would count there.
    """
    t["branch"], t["repo"] = branch, repo


def pr_opened(home: str, tid: str, number: int | None) -> None:
    """The thread's PR, by its number."""
    if tid and isinstance(number, int) and not isinstance(number, bool):  # as _thread reads it back
        _keep(home, {"did": "pr_opened", "id": threadid.resolve_any_id(tid) or tid, "pr": number})


def has_work(home: str, tid: str, made: Iterable[str] | None = None, repo: str | None = None) -> bool:
    """Whether a task may have anything to merge, such as a commit, a PR or a branch.

    It does with a commit or a PR that's its own now (list_commits, _prs), or, with made (the thread's branches that
    git has, here or on GitHub, as the caller reads them), any branch of its at all: the person's own commits and a PR
    opened outside Claude Code are never stamped, but they need its branch made. A merge never waits on a thread with
    none of them, such as one whose work was all in ignored files (its branch's name is kept and never made). repo:
    the repo the merge is in; a commit or PR in another repo is no work here. A branch stored with no repo, by a
    build before repos were kept, and a PR stamped with none count in every repo: the merge waits, the safe answer.
    So does a merge whose stamps can't be read.
    """
    if any(True for _ in made or ()):
        return True
    tid = threadid.resolve_any_id(tid) or tid
    v = read_store(home, (tid,))["threads"].get(tid) or {}
    try:
        at = _branch_now(v, _commits(home).get(tid) or ([], set()))
        places = [r for r, _ in list_commits(home, tid) if r] + ([at[0]] if at else [])
        prs = _prs(home, tid, v)
    except OSError:
        log_failure("threadstore.stamps")
        return True
    return any(repo is None or r in (None, repo) for r in [*places, *(r for _, r in prs)])


def read_thread(home: str, tid: str) -> StoreThread:
    """Return one task's entry with the branch and PR its stamps give, or an empty one without any.

    Its branch and PR are its own now: a commit or PR another task claimed isn't here, and one this task claimed is.
    Only the changes naming it are read: a merge asks this of each of its chat's threads, within the hook's few
    seconds.
    """
    tid = threadid.resolve_any_id(tid) or tid
    v = read_store(home, (tid,))["threads"].get(tid) or {}
    try:
        return _own_now(home, tid, v)
    except OSError:  # not a shortcut: stamps that can't be read take nothing back, so what's stored stands
        log_failure("threadstore.stamps")
        return v


def _own_now(home: str, tid: str, v: StoreThread) -> StoreThread:
    """Return a stored entry with the branch and PR its task has now, by the stamps."""
    out: StoreThread = {}
    if "session" in v:
        out["session"] = v["session"]
    if at := _branch_now(v, _commits(home).get(tid) or ([], set())):
        out["branch"] = at[1]
        if at[0]:
            out["repo"] = at[0]
    prs = _prs(home, tid, v)
    if prs:
        out["pr"] = v["pr"] if any(n == v.get("pr") for n, _ in prs) else prs[-1][0]
    return out


def _branch_now(v: StoreThread, commits: Commits) -> tuple[str | None, str] | None:
    """Return the repo and branch a task's commits are on now, or None when it has none.

    It's the stored one, which its last commit wrote, unless every commit the task had stamped there is another
    task's now. Then it's that of its last commit still its own. The repo is None for a branch stored before repos
    were kept.
    """
    live, ever = commits
    branch, repo = v.get("branch"), v.get("repo")

    def there(places: Iterable[Place]) -> bool:
        return any(b == branch and (repo is None or r == repo) for r, b in places)

    if branch and (there(live) or not there(ever)):
        return repo, branch
    return next(((r, b) for r, b in reversed(live) if r and b), None)


def _prs(home: str, tid: str, v: StoreThread) -> list[tuple[int, str | None]]:
    """Return a task's PRs, each its number and the repo it was stamped in, the last stamped last.

    Two repos can each have a PR of one number, so a PR is known by both. They're its stamps in force (prmarks), and the stored PR when no stamp ever named it for this task. The repo is
    None when nothing says which.
    """
    out: list[tuple[int, str | None]] = []
    for m in prmarks.stamps_of(tid, home):
        n, repo = m.get("number"), m.get("repo")
        if isinstance(n, int):
            pr = (n, repo if isinstance(repo, str) and repo else None)
            out = [*(x for x in out if x != pr), pr]
    n = v.get("pr")
    if n is not None and all(n != x for x, _ in out) and not prmarks.was_stamped(tid, n, home):
        out.append((n, None))
    return out


def list_prs(home: str, tid: str) -> list[tuple[int, str | None]]:
    """Return a task's PRs now, each its number and its repo's key, the last stamped last."""
    tid = threadid.resolve_any_id(tid) or tid
    return _prs(home, tid, read_store(home, (tid,))["threads"].get(tid) or {})


def list_commits(home: str, tid: str) -> list[Place]:
    """Return the repo and branch of each commit that's a task's own now, in the order they were made.

    By its stamps in commit-marks.jsonl, where a commit's last one says whose it is. The repo is None for a commit
    made where Shabash knows no repo, and the branch when nothing said it.
    """
    return (_commits(home).get(threadid.resolve_any_id(tid) or tid) or ([], set()))[0]


# each task's commits (_commits), beside the stamps they were made from
_COMMITS: list[tuple[commitmarks.Marks, dict[str, Commits]]] = []


def _commits(home: str) -> dict[str, Commits]:
    """Return each task's commits by its ID: the ones it still has, and each place it ever had one.

    The file is commit-marks.jsonl, read again only when it changes, so a merge asking about each of a chat's tasks
    reads it once. A commit's last line that names a task or takes the stamp back (`unfiled`) says whose it is, and
    a rebase's newest copy stands in for its original (rewrites.py). No file is no commit stamped yet; one that can't
    be read raises.
    """
    stamps = commitmarks.read_commit_marks(home)
    if _COMMITS and _COMMITS[0][0] is stamps:
        return _COMMITS[0][1]
    resolve = threadid.load_resolver()
    out: dict[str, Commits] = {}
    whose: dict[str, tuple[str | None, Place]] = {}  # each commit's last line, in the order they were first stamped
    newest: dict[str, str] = {}  # {a commit: the copy a rebase made of it last}
    replaced: set[str] = set()  # the commits a newer copy stands in for
    for m in stamps:
        sha, tid, repo, branch = m.get("sha"), resolve(m.get("id")), m.get("repo"), m.get("branch")
        if not isinstance(sha, str) or not (tid or m.get("unfiled")):
            continue  # a line naming no task says nothing of whose the commit is
        place = (maybe_text(repo) or None, maybe_text(branch) or None)
        whose[sha] = (None if m.get("unfiled") else tid, place)
        of = m.get("copy_of")
        if isinstance(of, str) and of != sha:
            replaced |= {of, newest.get(of, of)} - {sha}
            newest[of] = sha
        if tid and not m.get("unfiled"):
            out.setdefault(tid, ([], set()))[1].add(place)
    for sha, (tid, place) in whose.items():
        if tid and sha not in replaced:
            out[tid][0].append(place)
    _COMMITS[:] = [(stamps, out)]
    return out


def read_store(home: str, ids: tuple[str, ...] = ()) -> ThreadStore:
    """Return the whole store, with every change made since its file was written.

    It's threadstore.json with the changes since, in the order of their IDs. ids: the entries of these chats and
    threads are up to date, the rest may not be (_changed).
    """
    d = _since(home, _before(home), ids)
    return {"sessions": dict(sorted(d["sessions"].items())), "threads": dict(sorted(d["threads"].items()))}


def on_branch(home: str, branch: str, repo: str | None = None) -> dict[str, StoreThread]:
    """Return the tasks whose commits are on a repo's branch now, by ID.

    repo: the repo's key, None when it isn't known: then the branch of that name in any repo is a possible match, and
    so is a branch stored with no repo. It doesn't look at the whole store (a prompt's hook asks it), only at the
    tasks the file, a change or a stamp ever put there, then only at the changes naming those, as one may have moved
    since.
    """
    d = _since(home, _before(home), (branch,))
    put = [t for t, v in d["threads"].items() if v.get("branch") == branch]
    commits: dict[str, Commits] = {}
    try:
        commits = _commits(home)
    except OSError:  # not a shortcut: stamps that can't be read take nothing back, so what's stored stands
        log_failure("threadstore.stamps")
    # the branch each task's last commit in each repo is on, for those with a commit of their own on this one
    last = {
        t: {r: b for r, b in live if r and b} for t, (live, _) in commits.items() if any(b == branch for _, b in live)
    }
    ids = tuple(dict.fromkeys([*put, *last]))
    if ids:
        d = _since(home, d, ids)
    out: dict[str, StoreThread] = {}
    for t in ids:
        v = d["threads"].get(t) or {}
        at = _branch_now(v, commits.get(t) or ([], set()))
        places = [*last.get(t, {}).items(), *([at] if at else [])]
        its = [r for r, b in places if b == branch and (repo is None or r in (None, repo))]
        if its:
            entry = v.copy()
            entry["branch"] = branch
            if its[0]:
                entry["repo"] = its[0]
            out[t] = entry
    return out


def _before(home: str) -> ThreadStore:
    """Return the store as its file has it, making the file the first time.

    The file is threadstore.json. The first read on a Mac makes it from the hooks' own records (_replay) and keeps
    it.
    """
    d = _load(home)
    if d is None:
        d = _replay(home, {"sessions": {}, "threads": {}})
        try:
            _save(home, d)
        except OSError:  # not a shortcut: a full disk. The answer is whole, and the next read makes the file
            log_failure("threadstore.save")
    return d


def _since(home: str, d: ThreadStore, ids: tuple[str, ...]) -> ThreadStore:
    """Return a store with the changes made since added, even when their log can't be read.

    They're added by _changed. Changes that can't be read: d with what the hooks' own records say on top, which
    every commit and PR is in too, so a merge that waits on one still waits, and so does one waiting on what only
    the file has (a branch stored before repos were kept).
    """
    try:
        return _changed(home, d, ids)
    except OSError:
        return _replay(home, d)


def _whole(p: str, ids: tuple[str, ...] = ()) -> Iterator[dict[str, object]]:
    """Yield each whole JSON record in a file, skipping a line cut off mid-write.

    ids: only the lines naming one of these (and perhaps a few more), the others not parsed. Several are found in
    one pass, however many, by each line's own names, never looked for one by one.
    """
    one = json.dumps(ids[0]) if len(ids) == 1 else ""  # "" is in every line
    many = {json.dumps(i).split('"')[1] for i in ids if not one}  # up to a quote in the name, as a line's is split too
    with own.open_text(p, errors="replace") as fh:
        for line in fh:
            if one not in line or (many and many.isdisjoint(line.split('"'))):
                continue
            try:
                x = json.loads(line)
            except ValueError:  # not a shortcut: a line cut off mid-write holds no record; the whole ones do
                continue
            if isinstance(x, dict):
                yield x


def _lines(p: str) -> Iterator[dict[str, object]]:
    """Each whole JSON line of a file of the hooks' records; none when there's no file."""
    try:
        yield from _whole(p)
    except OSError:  # not a shortcut: no such file is no records of that kind yet
        return


def _replay(home: str, d: ThreadStore) -> ThreadStore:
    """Add to a store what the hooks' own records say of each session, commit and PR.

    The store is d, and they say each chat's marks with a thread ID (_take); each stamped commit's branch
    (commit-marks.jsonl) and each stamped PR (pr-marks.jsonl), in the order they were written.
    """
    try:
        names = own.list_folder(os.path.join(home, "marks"))
    except OSError:  # not a shortcut: no marks folder is no chat that named a task yet
        names = []
    chats = [n[: -len(".jsonl")] for n in names if n.endswith(".jsonl")]  # each file is named by its chat's ID
    _take(d, [m for sid in chats for m in _marks(home, sid)])
    resolve = threadid.load_resolver()
    try:
        stamps = commitmarks.read_commit_marks(home)
    except OSError:  # as _lines: the marks and PRs still say what they do
        log_failure("threadstore._replay")
        stamps = ()
    for c in stamps:
        cid, branch, csid = c.get("id"), c.get("branch"), c.get("sid")
        repo = c.get("repo")  # none: made in no repo Shabash knows (record_commit)
        if isinstance(cid, str) and isinstance(branch, str) and isinstance(repo, str):
            _set_branch(d["threads"].setdefault(resolve(cid) or cid, {}), branch, repo)
            if isinstance(csid, str):
                _ran_on(d, csid, branch)
    for tid, number in prmarks.by_thread(home).items():  # the one reader of pr-marks.jsonl, `unfiled` lines applied
        d["threads"].setdefault(tid, {})["pr"] = number
    return d


def list_sessions(home: str, tid: str) -> list[str]:
    """Return the IDs of the sessions linked to a thread.

    Each one its log names, then each the store has on it. The log is in the order things happened, so the first to
    work on the thread comes first. The store adds a session from before threads had logs."""
    return link_sessions(home, [tid])[tid]


def link_sessions(home: str, tids: Iterable[str]) -> dict[str, list[str]]:
    """Return the sessions linked to each of these threads, from one read of the store.

    Each thread's are as list_sessions gives them."""
    import threadlog  # lazy: start-up

    resolve = threadid.load_resolver()
    linked: dict[str, list[object]] = {t: [e.get("sid") for e in threadlog.read_events(home, t)] for t in tids}
    for sid, chat in read_store(home)["sessions"].items():
        for t in chat.get("threads") or []:
            if (now := resolve(t)) in linked:
                linked[now].append(sid)
    return {t: list(dict.fromkeys(s for s in sids if isinstance(s, str) and s)) for t, sids in linked.items()}
