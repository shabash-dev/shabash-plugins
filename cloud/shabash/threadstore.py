"""Which chat holds which threads, by ID, written by the hooks as it happens (Robin, 28 Oct: "id hash matches between
threads and sessions or at least 1 session = array of multiple threads and each thread : 1 session"). A row, /thread
and Open session find a thread's chat here in one lookup, never by waiting for a refresh to read every transcript.

  ~/.shabash/threadstore.json
    {"sessions": {chat id: {"threads": [thread ids, in the order the chat took them up to work on],
                            "filed": [thread ids it filed for later, never worked on here],
                            "branches": [the git branches its turns ran on, first seen first]}},
     "threads":  {thread id: {"session": the chat it's in now, the last to take it up (a thread continued in a new chat
                                         moves to it; Robin, 28 Oct),
                              "branch": the branch its commits are on, "repo": the repo it's in (the key of the
                                        folder the commit was made in: a commit in no repo Shabash knows stores none),
                              "pr": its PR's number}}}

  took(home, sid, tid)            a chat took up a thread (a mark with its ID): in the chat's threads, and in that chat
  filed(home, sid, tid)           a chat filed a thread for later (a mark that asked it): the thread is that chat's
                                  until a chat takes it up, and never one of the threads it worked on
  ran_on(home, sid, branch)       a chat's turn ran on a branch
  committed(home, tid, branch, repo)  a commit of the thread's is on a branch, in a repo
  pr_opened(home, tid, number)    the thread's PR
  has_work(home, tid, made, repo) a commit or a PR of the thread's is recorded, or a branch of its is made: something a
                                  merge in that repo can wait on
  read(home)                      the store; made first from what the hooks kept before it (_filled), once

It lives in Shabash's own folder, beside marks/, where Claude can't edit it. Written whole (a temp file moved over
it) under a lock on .threadstore.lock, so two hooks at once never lose each other's write.

Every thread ID is kept as it is now (threadid.resolve): a mark from before 15 Oct carries a name-made ID, which the
store files under the random one that replaced it.

Standalone (the standard library, own, prmarks and threadid), so the hooks carry a copy (plugin/hooks/threadstore.py,
made by mac/build.sh)."""

from __future__ import annotations

import contextlib, fcntl, json, os

import own  # Shabash's own files, never recorded as a read of the person's
from base import texts  # a list's text items, as a JSON file has them
import prmarks  # which thread each PR is the work of, by its number
import threadid  # a thread's ID as it is now

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Iterable, Iterator

    from records import StoreChat, StoreThread, ThreadStore  # the engine's: the hooks' copy has none, read only here

FILE = "threadstore.json"
LOCK = ".threadstore.lock"


def _path(home: str) -> str:
    return os.path.join(home, FILE)


def _load(home: str) -> ThreadStore | None:
    """The store as kept, or None when there's none yet. A file that doesn't parse (cut off by a full disk) is None too:
    _filled makes it again from the hooks' own records. Each chat and thread is taken in its shape (_chat, _thread): an
    entry of another shape is left out, so the hook reading it on every prompt never stops on one."""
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
        out["threads"] = texts(v["threads"])
    if isinstance(v.get("filed"), list):
        out["filed"] = texts(v["filed"])
    if isinstance(v.get("branches"), list):
        out["branches"] = texts(v["branches"])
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
    tmp = os.path.join(home, f".{FILE}.{os.getpid()}.tmp")
    with own.open(tmp, "w") as fh:
        json.dump(d, fh, sort_keys=True)
    os.chmod(tmp, 0o600)
    os.replace(tmp, _path(home))


@contextlib.contextmanager
def _changing(home: str) -> Iterator[ThreadStore]:
    """The store, for one change, under the lock: saved once the block ends, only when the block changed it (every
    prompt says its chat's branch, which is new only when the chat moves) or when it was just made from the records."""
    os.makedirs(home, exist_ok=True)
    with own.open(os.path.join(home, LOCK), "a") as lk:
        fcntl.flock(lk.fileno(), fcntl.LOCK_EX)
        d = _load(home)
        was = None if d is None else json.dumps(d, sort_keys=True)
        if d is None:
            d = _filled(home)
        yield d
        if json.dumps(d, sort_keys=True) != was:
            _save(home, d)


def _session(d: ThreadStore, sid: str) -> StoreChat:
    s = d["sessions"].setdefault(sid, {})
    s.setdefault("threads", [])
    s.setdefault("filed", [])
    s.setdefault("branches", [])
    return s


def _took(d: ThreadStore, sid: str, tid: str) -> None:
    tid = threadid.resolve(tid) or tid
    s = _session(d, sid)
    if tid not in s["threads"]:
        s["threads"].append(tid)
    d["threads"].setdefault(tid, {})["session"] = sid


def _filed(d: ThreadStore, sid: str, tid: str) -> None:
    tid = threadid.resolve(tid) or tid
    fs = _session(d, sid)["filed"]
    if tid not in fs:
        fs.append(tid)
    d["threads"].setdefault(tid, {}).setdefault("session", sid)  # a chat that takes it up later has it then


def filed(home: str, sid: str, tid: str) -> None:
    """A chat filed a thread for later: it's that chat's until a chat takes it up, and not one it worked on."""
    if sid and tid:
        with _changing(home) as d:
            _filed(d, sid, tid)


def took(home: str, sid: str, tid: str) -> None:
    """A chat took up a thread: it's in the chat's threads, and the thread is in that chat now."""
    if sid and tid:
        with _changing(home) as d:
            _took(d, sid, tid)


def ran_on(home: str, sid: str, branch: str | None) -> None:
    """A chat's turn ran on this branch."""
    if sid and branch:
        with _changing(home) as d:
            bs = _session(d, sid)["branches"]
            if branch not in bs:
                bs.append(branch)


def committed(home: str, tid: str, branch: str | None, repo: str | None) -> None:
    """A commit of the thread's is on this branch, in this repo (its folder's key). A commit in no repo Shabash knows
    (repo None: a folder not ticked) is no branch any merge can wait on, so it stores nothing (26 Nov: a commit in
    shabash-growth's master, not ticked, held shabash's chat branch out of main)."""
    if tid and branch and repo:
        with _changing(home) as d:
            _set_branch(d["threads"].setdefault(threadid.resolve(tid) or tid, {}), branch, repo)


def _set_branch(t: StoreThread, branch: str, repo: str) -> None:
    """The thread's branch and the repo it's in, together: a branch kept with an older commit's repo would count there."""
    t["branch"], t["repo"] = branch, repo


def pr_opened(home: str, tid: str, number: int | None) -> None:
    """The thread's PR, by its number."""
    if tid and isinstance(number, int) and not isinstance(number, bool):  # as _thread reads it back
        with _changing(home) as d:
            d["threads"].setdefault(threadid.resolve(tid) or tid, {})["pr"] = number


def has_work(home: str, tid: str, made: Iterable[str] | None = None, repo: str | None = None) -> bool:
    """Whether the thread may have anything to merge: a commit stamped for it (committed), a PR (pr_opened), or, with
    made (the thread's branches that git has, here or on GitHub, as the caller reads them), any branch of its at all:
    the person's own commits and a PR opened outside Claude Code are never stamped, but they need its branch made. A
    merge never waits on a thread with none of them (Robin, 13 Nov: five rows whose work was all in ignored files held
    #891, #895 and #901; their branches' names were kept and never made). repo: the repo the merge is in; a branch
    stored in another repo is no work here (26 Nov: a commit in shabash-growth's master held shabash's chat branch). One
    stored with no repo, by a build before repos were kept (which drops the key when it writes the store), counts in
    every repo: the merge waits, the safe answer."""
    t = read(home)["threads"].get(threadid.resolve(tid) or tid) or {}
    here = bool(t.get("branch")) and (repo is None or t.get("repo") in (None, repo))
    return bool(here or t.get("pr") or any(True for _ in made or ()))


def read(home: str) -> ThreadStore:
    """The store. The first read on a Mac makes it from the hooks' own records (_filled) and keeps it."""
    d = _load(home)
    if d is not None:
        return d
    with _changing(home) as d:
        return d


def _lines(p: str) -> Iterator[dict[str, object]]:
    """Each whole JSON line of a file (a line cut off mid-write is skipped); none when there's no file."""
    try:
        with own.open_text(p, errors="replace") as fh:
            for line in fh:
                try:
                    x = json.loads(line)
                except ValueError:  # not a shortcut: a line cut off mid-write holds no record; the whole ones do
                    continue
                if isinstance(x, dict):
                    yield x
    except OSError:  # not a shortcut: no such file is no records of that kind yet
        return


def _filled(home: str) -> ThreadStore:
    """The store as the hooks' records before it say: each chat's marks with a thread ID (marks/<chat>.jsonl), taken up
    (or filed, a mark that asked it) in time order across chats, so a thread is in the last chat to take it up; each stamped commit's branch
    (commit-marks.jsonl) and each stamped PR (pr-marks.jsonl), in the order they were written."""
    d: ThreadStore = {"sessions": {}, "threads": {}}
    took_at = []  # (when, chat, thread, whether it was only filed)
    md = os.path.join(home, "marks")
    try:
        names = sorted(own.listdir(md))
    except OSError:  # not a shortcut: no marks folder is no chat that named a task yet
        names = []
    for name in names:  # no ID: each file is named by its chat's ID (chat_marks.keep_mark), read as that ID
        if not name.endswith(".jsonl"):
            continue
        sid = name[: -len(".jsonl")]
        for m in _lines(os.path.join(md, name)):
            tid, t = m.get("id"), m.get("t")
            if isinstance(tid, str):  # a mark's time, in ms, as keep_mark writes it: a number
                took_at.append((int(t) if isinstance(t, (int, float)) else 0, sid, tid, bool(m.get("asked"))))
    for _, sid, tid, asked in sorted(took_at):
        (_filed if asked else _took)(d, sid, tid)
    for c in _lines(os.path.join(home, "commit-marks.jsonl")):
        cid, branch, csid = c.get("id"), c.get("branch"), c.get("sid")
        repo = c.get("repo")  # none: made in no repo Shabash knows (committed)
        if isinstance(cid, str) and isinstance(branch, str) and isinstance(repo, str):
            _set_branch(d["threads"].setdefault(threadid.resolve(cid) or cid, {}), branch, repo)
            if isinstance(csid, str):
                bs = _session(d, csid)["branches"]
                if branch not in bs:
                    bs.append(branch)
    for tid, number in prmarks.by_thread(home).items():  # the one reader of pr-marks.jsonl, `unfiled` lines applied
        d["threads"].setdefault(tid, {})["pr"] = number
    return d
