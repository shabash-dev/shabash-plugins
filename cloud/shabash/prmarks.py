"""Which thread each PR is the work of, by its number in its repo.

The file is ~/.shabash/pr-marks.jsonl, the one sure link from a PR to its thread, matched by ID.

A line is stamped when the link is made, and the file is never edited: the hook's when gh opens a PR
(commit_stamps.stamp_pr), and the app's when it first lists a PR opened
anywhere else from a branch linked to a thread, or any PR whose description carries an ID line, merged or a
teammate's (review.stamp_by_branch). A newer line marked `unfiled` takes back the earlier stamps of its PR in its repo.

Only a stamp that says how it was made (HOWS) is sure. An older stamp could name the thread its chat had moved on to,
so a thread is closed by its PR's sure stamp or ID line (of_pr), never by an older stamp.

Standalone (the standard library, flags, own, ghrepo, threadid and threadlog), so the hooks carry a copy (plugin/hooks/prmarks.py,
made by mac/build.sh)."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Callable, Collection, Generic, Hashable, Literal, Mapping, NamedTuple, Optional
from typing import Sequence, TypeVar, get_args

import base  # a JSON-lines file's records (a line cut off mid-write skipped), and its locked append
import flags  # the data folder, found the way the hooks find it
import ghrepo  # a renamed repo's name now: a stamp keeps the address its PR had
import own  # its own files, never recorded
import threadid
import logshapes, threadlog  # each stamp naming its thread is a `pr` line of its log, and a PR's address

if TYPE_CHECKING:
    import re

FILE = "pr-marks.jsonl"
ADDRESS = logshapes.PR_ADDRESS  # a PR's address: its owner/name, then its number
# gh opened it where Shabash saw; filed by its branch's link; by its ID line; by the commits made on its branch
How = Literal["opened", "branch", "line", "commits"]
HOWS: tuple[How, ...] = get_args(How)
ID_MAX = 400  # longer than any thread id the hook makes; a longer one isn't an id (marks.whole_id)


class Stamp(NamedTuple):
    """One line's link from a PR to a thread, as _stamps keeps it under the PR's number."""

    repo: Optional[str]  # the repo key it was stamped in, None: any repo's
    thread: str  # the thread, by ID
    sure: bool  # it says how it was made (HOWS)
    line: int  # its line in the file


class Made(NamedTuple):
    """A PR as a stamp names it, with its thread taken back by any later unfiled line."""

    number: int
    repo: Optional[str]  # the repo key it was stamped in
    address: Optional[str]  # owner/name from its address, None without one
    thread: Optional[str]  # its thread, by ID, None for a chat's PR to main or one unfiled
    session: Optional[str]  # the chat that opened it, by session ID, None when the line names none


# which file, as it was when read, and the renamed repos' names it was read with (ghrepo.names_now)
_At = tuple[str, int, int, dict[str, str]]
# the file as last read, by its identity: its stamps both ways and its lines, so a run over every thread reads it once
_READ: list[tuple[_At, dict[int, list[Stamp]], list[Made], list[dict[str, object]]]] = []

_R = TypeVar("_R")
_K = TypeVar("_K", bound=Hashable)


class _Grouped(Generic[_K, _R]):
    """One of _read's lists by a key, grouped once for as long as _read keeps that list.

    An answer about one PR or repo then reads its own records, not every one. Each has its place in the list, so
    groups put together keep the file's order."""

    def __init__(self, key: Callable[[_R], _K]) -> None:
        self._key = key
        # the list and its groups in one value, so a thread never sees one read's list with another's groups
        self._kept: tuple[list[_R] | None, dict[_K, list[tuple[int, _R]]]] = (None, {})

    def of(self, records: list[_R]) -> dict[_K, list[tuple[int, _R]]]:
        """Return the records by their key, each with its place in the list."""
        kept = self._kept
        if kept[0] is not records:
            groups: dict[_K, list[tuple[int, _R]]] = {}
            for i, r in enumerate(records):
                groups.setdefault(self._key(r), []).append((i, r))
            kept = self._kept = (records, groups)
        return kept[1]


def _line_number(line: Mapping[str, object]) -> float | None:
    """Return the PR number a line names, or None when it isn't a number."""
    n = line.get("number")
    return n if isinstance(n, (int, float)) else None


# the stamped PRs by repo key and number (sessions_of)
_BY_PR: _Grouped[tuple[str | None, int], Made] = _Grouped(lambda m: (m.repo, m.number))
# by the repo each is in (list_prs_made): its owner/name in lower case, or its repo key when it has no address
_BY_REPO: _Grouped[tuple[str | None, str | None], Made] = _Grouped(
    lambda m: (m.address.lower(), None) if m.address else (None, m.repo)
)
# and the lines as written, by the number each names (opened_in)
_LINES: _Grouped[float | None, dict[str, object]] = _Grouped(_line_number)


def find_marks_file(home: str | None = None) -> str:
    return os.path.join(home or flags.find_data_home(), FILE)


def by_thread(home: str | None = None) -> dict[str, int]:
    """Return the PR number stamped last for each thread, by thread ID.

    {thread id: the PR number stamped last for it}, each ID as it is now, the `unfiled` lines applied
    (threadstore's thread → PR)."""
    lines = sorted((at, t, n) for n, xs in _stamps(home).items() for _, t, _, at in xs)
    return {t: n for _, t, n in lines}


def of_thread(repo: str | None, tid: str, home: str | None = None) -> list[int]:
    """Return the PR numbers whose sure stamp names one thread in one repo, lowest first.

    The thread is tid, in the repo with key repo, as thread_of reads it."""
    stamps = _stamps(home)
    return sorted(n for n in stamps if thread_of(repo, n, sure=True, stamps=stamps) == tid)


def _stamps(home: str | None) -> dict[int, list[Stamp]]:
    """Return each PR number's stamps, oldest first, with the unfiled lines applied.

    {PR number: its stamps, oldest first}, the `unfiled` lines applied. Read again when the file changes."""
    return _read(home)[0]


def list_prs_made(repo: str | None, address: str, home: str | None = None) -> list[Made]:
    """Return every PR stamped in one repo, oldest first, with or without a thread.

    A PR counts by the owner/name in its address (address, any case, or one it had before a rename), the PR's own repo, so a PR opened with `--repo` elsewhere never counts here; else, for a stamp with no
    address, by the repo key it carries. A chat's PR to main names its chat by session ID and no thread."""
    names, its = _names(home), []
    for (at, key), group in _BY_REPO.of(_read(home)[1]).items():
        if ghrepo.is_one_repo(at, address, names) if at else key == repo:
            its += group
    return [m for _, m in sorted(its, key=lambda x: x[0])]


def opened_in(address: str, number: int, home: str | None = None) -> set[str]:
    """Return the repo keys of the chats that opened one PR of a GitHub repo.

    The PR is number of the GitHub repo address (owner/name, any case), and the chats are its `opened` stamps, the ones gh pr create made where Shabash saw. Never a `branch` or `line` stamp: those file a PR
    to a thread from a folder that read it, whoever opened it."""

    names, out = _names(home), set()
    for _, m in _LINES.of(_read(home)[2]).get(number, []):
        addr = ADDRESS.match(str(m.get("url") or ""))
        if m.get("how") == "opened" and m.get("repo") and addr:
            if ghrepo.is_one_repo(addr.group(1), address, names) and int(addr.group(2)) == number:
                out.add(str(m["repo"]))
    return out


def read_lines(home: str | None = None) -> list[dict[str, object]]:
    """Return the file's lines as written, oldest first, each a copy.

    Copies, so the cache stays as read."""
    return [dict(x) for x in _read(home)[2]]


def _names(home: str | None) -> dict[str, str]:
    """Return the renamed repos' names now, by their old ones, as the data folder home keeps them."""
    return ghrepo.names_now(home or flags.find_data_home())


def _same(addr: re.Match[str] | None, said: object, x: Made, names: Mapping[str, str]) -> bool:
    """Return whether an unfiled line names the same PR as one of the stamps already made.

    The line is given by its address match and its raw repo. It names the PR one of list_prs_made's stamps is by the
    owner/name in its address when it has one, else by its repo key (none: every repo's), as list_prs_made counts
    stamps."""
    if addr is not None:
        return ghrepo.is_one_repo(x.address, addr.group(1), names)
    return said in (None, x.repo)


def _taken_back(
    addr: re.Match[str] | None, said: object, x: Stamp, stamp: Mapping[str, object], names: Mapping[str, str]
) -> bool:
    """Return whether an unfiled line takes back a stamp of its number, whose line as written is given.

    By owner/name when both lines have an address, as _same reads it, so never another repo's PR of that number; else
    by repo key."""
    its = ADDRESS.match(str(stamp.get("url") or ""))
    if addr and its:
        return ghrepo.is_one_repo(addr.group(1), its.group(1), names)
    return said in (None, x.repo)


def read_state(home: str | None = None) -> _At | None:
    """Return what the file is now, or None when no PR is stamped yet.

    Every answer here is read again when this changes, so an answer kept on them elsewhere stands while it's the same."""
    p = find_marks_file(home)
    try:
        st = own.read_stat(p)
    except OSError:
        return None
    return p, st.st_mtime_ns, st.st_size, _names(home)


def _read(home: str | None) -> tuple[dict[int, list[Stamp]], list[Made], list[dict[str, object]]]:
    """Read the file's stamps both ways, with the unfiled lines applied, and its lines as written.

    The stamps both ways are _stamps' and list_prs_made's. Read again when the file, or a repo's name, changes."""

    at = read_state(home)
    if at is None:
        return {}, [], []
    p, _, _, names = at
    if _READ and _READ[0][0] == at:
        return _READ[0][1], _READ[0][2], _READ[0][3]
    out: dict[int, list[Stamp]] = {}
    prs: list[Made] = []
    places: dict[int, list[int]] = {}  # each PR number's places in prs, so an unfiled line looks at its own PR's only
    with own.open_text(p, errors="ignore") as fh:
        lines = list(base.json_records(fh))
    resolve = threadid.load_resolver()
    for i, m in enumerate(lines):
        n, tid = m.get("number"), m.get("id")
        if not isinstance(n, int) or isinstance(n, bool):
            continue
        repo, said = base.ensure_text(m.get("repo")) or None, m.get("repo")
        addr = ADDRESS.match(str(m.get("url") or ""))
        if m.get("unfiled"):
            out[n] = [x for x in out.get(n, []) if not _taken_back(addr, said, x, lines[x.line], names)]
            # a PR's own stamps: by its address when the line has one, else by its repo key, as made counts them
            if not (m.get("url") and (addr is None or int(addr.group(2)) != n)):  # unreadable: nothing sure
                for k in places.get(n, ()):
                    if _same(addr, said, prs[k], names):
                        prs[k] = prs[k]._replace(thread=None)
            continue
        sure, tid = (
            m.get("how") in HOWS,
            str(resolve(tid)) if isinstance(tid, str) and 0 < len(tid) <= ID_MAX else None,
        )
        if tid:
            out.setdefault(n, []).append(Stamp(repo, tid, sure, i))
        if m.get("url") and (addr is None or int(addr.group(2)) != n):
            continue  # an address that can't be read, or names another number, says nothing sure of this PR
        places.setdefault(n, []).append(len(prs))
        prs.append(Made(n, repo, addr.group(1) if addr else None, tid, str(m["sid"]) if m.get("sid") else None))
    _READ[:] = [(at, out, prs, lines)]
    return out, prs, lines


def of_chat(repo: str | None, sid: str, home: str | None = None) -> list[Made]:
    """Return the PRs one chat opened in one repo with no thread of their own, oldest first.

    The chat is sid, the repo the one with key repo: a chat's PR to main, or an agent's it sent, stamped by its
    session ID. The `unfiled` lines are applied. A PR opened with `--repo` elsewhere is here too: is_at tells it
    from this repo's PR of the same number."""
    return [m for m in _read(home)[1] if m.session == sid and not m.thread and m.repo == repo]


def sessions_of(repo: str | None, number: object, url: object, home: str | None = None) -> set[str]:
    """Return the sessions stamped as opening one PR, by its number and address in the repo with key repo.

    Looked up in an index by (repo, number), as a database answers a lookup by key from an index rather than a scan,
    so a page of many rows reads each PR's own stamps, not every stamp for each row."""
    if not isinstance(number, int) or isinstance(number, bool):
        return set()
    its = _BY_PR.of(_read(home)[1]).get((repo, number), [])
    return {m.session for _, m in its if m.session and is_at(m, url, home)}


def of_task(repo: str | None, tid: str, home: str | None = None) -> list[Made]:
    """Return the stamps of the PRs that are one task's work in one repo, oldest first.

    The task is tid, the repo the one with key repo, and the PRs of_thread's, each stamp with its address for is_at."""
    its = set(of_thread(repo, tid, home))
    return [m for m in _read(home)[1] if m.number in its and m.thread == tid and m.repo in (None, repo)]


def is_at(m: Made, url: object, home: str | None = None) -> bool:
    """Whether a stamped PR is the PR at a GitHub address.

    The same owner/name, in any case or as it was before a rename, and number. A stamp with no address names its PR by number in the repo it was stamped in, so it is by number alone."""

    at = ADDRESS.match(url) if isinstance(url, str) else None
    if m.address is None:
        return at is None or int(at.group(2)) == m.number
    if at is None or int(at.group(2)) != m.number:
        return False
    # the same name needs no list of renames, so the file they're in isn't looked at for each PR
    return ghrepo.is_same_repo(at.group(1), m.address) or ghrepo.is_one_repo(at.group(1), m.address, _names(home))


def stamps_of(tid: str, home: str | None = None) -> list[dict[str, object]]:
    """Return each stamp in force for a PR of one thread, as its line says it, oldest first.

    The thread is tid, as thread_of reads it in the stamp's own repo. This is what an old thread moved into the record
    takes (oldthreads)."""
    lines = _read(home)[2]
    return [dict(lines[i]) for i in sorted(_in_force(home).get(tid, ()))]  # copies: the cache stays as read


def was_stamped(tid: str, number: int, home: str | None = None) -> bool:
    """Return whether any stamp ever named one PR number as a thread's, one taken back since included.

    The thread is tid, by its ID as it is now. With no stamp in force too (stamps_of), the PR is another thread's."""
    resolve = threadid.load_resolver()
    return any(
        m.get("number") == number and not m.get("unfiled") and resolve(m.get("id")) == tid for m in _read(home)[2]
    )


# each thread's stamps in force, by the file's identity as _READ last read it (_in_force)
_IN_FORCE: list[tuple[_At, dict[str, set[int]]]] = []


def _in_force(home: str | None) -> dict[str, set[int]]:
    """Return the lines of each thread's stamps in force.

    {thread: the lines of its stamps in force}: each stamp whose PR's thread (thread_of, in the stamp's own repo)
    is the thread it names. Worked out once for each state of the file, so a run over every thread (stamps_of) reads
    it once."""
    stamps = _stamps(home)
    if not stamps:  # no file, or none stamped for a thread: _READ may still hold another data folder's
        return {}
    if _IN_FORCE and _IN_FORCE[0][0] == _READ[0][0]:
        return _IN_FORCE[0][1]
    out: dict[str, set[int]] = {}
    for n, xs in stamps.items():
        for r, t, _, at in xs:
            if thread_of(r, n, stamps=stamps) == t:
                out.setdefault(t, set()).add(at)
    _IN_FORCE[:] = [(_READ[0][0], out)]
    return out


def thread_of(
    repo: str | None,
    number: object,
    among: Collection[str] | None = None,
    home: str | None = None,
    sure: bool = False,
    stamps: Mapping[int, Sequence[Stamp]] | None = None,
) -> str | None:
    """Return the thread stamped last for one PR in one repo, or None when none is.

    The PR is number in the repo with key repo (a stamp with no repo counts for any), and the thread one of among
    (the project's thread IDs) if given; sure: only a stamp that says how it was made. stamps: what _stamps gave,
    for a caller asking about many PRs from one read of the file."""
    if not isinstance(number, int) or isinstance(number, bool):
        return None
    for r, t, s, _ in reversed((_stamps(home) if stamps is None else stamps).get(number, [])):
        if r in (None, repo) and (among is None or t in among) and (s or not sure):
            return t
    return None


def of_pr(
    repo: str | None, pr: Mapping[str, object], home: str | None = None, among: Collection[str] | None = None
) -> str | None:
    """Return the thread a PR is the work of, by its sure stamp, else its description's ID line.

    pr is the PR as gh listed it: {number, body}, or an open PR as ghprs.fetch_your_prs keeps it, with its ID line already read into "thread" and its
    body dropped. The stamp is the last sure one for its number in repo, in the data folder home, that names one of
    among (the project's threads) when given. The ID line is for a PR opened before stamps, and isn't checked against
    among. This is the one rule for a PR's own thread: the hooks' merge hold and the page's rows (row_threads) both
    call it."""
    return thread_of(repo, pr.get("number"), among, home=home, sure=True) or (
        threadid.resolve_any_id(pr["thread"]) if "thread" in pr else threadid.in_pr(pr.get("body"))
    )


def stamp_prs(recs: Sequence[Mapping[str, object]], home: str | None = None, by: str | None = None) -> None:
    """Add each record as a line of the file, all at once.

    Each record has number, url, repo, how, and id with task, or no_thread. Several hooks and the app write here, one
    at a time. Each one that names its thread is also a `pr` line of that thread's own log
    (threadlog), made by `by`: the agent whose hook saw gh open it, else Shabash, which found it on GitHub."""
    if not recs:
        return
    base.append_lines(find_marks_file(home), recs)

    for r in recs:
        n = base.maybe_whole(r.get("number"))
        if n is not None and r.get("id"):
            threadlog.note_event(
                home or flags.find_data_home(),
                r["id"],
                {
                    "at": base.ensure_text(r.get("at")),
                    "by": by or logshapes.SHABASH,
                    "kind": "pr",
                    "number": n,
                    "url": base.maybe_text(r.get("url")),
                    "how": base.maybe_text(r.get("how")),
                    "sid": base.maybe_text(r.get("sid")),
                    "branch": base.maybe_text(r.get("branch")),
                    "repo": base.maybe_text(r.get("repo")),
                },
            )
