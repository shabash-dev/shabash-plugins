"""Which thread each PR is the work of, by its number in its repo: ~/.shabash/pr-marks.jsonl, the one sure link from a
PR to its thread (Robin, 13 Oct: by ids; 6 Nov: "we should be able to find the thread by the pr id").

A line is stamped when the link is made, and the file is never edited: the hook's when gh opens a PR
(commit_stamps.stamp_pr), and the app's when it first lists a PR opened
anywhere else from a branch linked to a thread, or any PR whose description carries an ID line, merged or a
teammate's (review.stamp_by_branch). A newer line marked `unfiled` takes back the earlier stamps of its PR in its repo.

A stamp made since 6 Nov says how it was made (HOWS), and only those are sure: before then a stamp could name the
thread its chat had moved on to (20 Oct: #147), so the page closed a thread by its PR's ID line only, never by an old
stamp (Robin, 29 Oct).

Standalone (the standard library, flags, own, bgjobs, threadid and threadlog), so the hooks carry a copy (plugin/hooks/prmarks.py,
made by mac/build.sh)."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Collection, Literal, Mapping, Optional, Sequence, Tuple, get_args

import base  # a JSON-lines file's records (a line cut off mid-write skipped), and its locked append
import flags  # the data folder, found the way the hooks find it
import own  # its own files, never recorded
import threadid

if TYPE_CHECKING:
    import re

FILE = "pr-marks.jsonl"
ADDRESS = r"https?://(?:www\.)?[^/]+/([^/]+/[^/]+)/pull/(\d+)/?$"  # a PR's address: its owner/name, then its number
How = Literal["opened", "branch", "line"]  # gh opened it where Shabash saw; filed by its branch's link; by its ID line
HOWS: tuple[How, ...] = get_args(How)
ID_MAX = 400  # longer than any thread id the hook makes; a longer one isn't an id (marks.whole_id)

Stamp = Tuple[Optional[str], str, bool, int]  # (repo key or None, thread id, whether it's sure, its line in the file)
# a PR as a stamp names it: (number, repo key or None, owner/name from its address or None, thread or None, chat's
# session ID or None), the `unfiled` lines applied to its thread
Made = Tuple[int, Optional[str], Optional[str], Optional[str], Optional[str]]
# the file as last read, by its identity: its stamps both ways and its lines, so a run over every thread reads it once
_READ: list[tuple[tuple[str, int, int], dict[int, list[Stamp]], list[Made], list[dict[str, object]]]] = []


def path(home: str | None = None) -> str:
    return os.path.join(home or flags.home(), FILE)


def by_thread(home: str | None = None) -> dict[str, int]:
    """{thread id: the PR number stamped last for it}, each ID as it is now, the `unfiled` lines applied
    (threadstore's thread → PR)."""
    lines = sorted((at, t, n) for n, xs in _stamps(home).items() for _, t, _, at in xs)
    return {t: n for _, t, n in lines}


def of_thread(repo: str | None, tid: str, home: str | None = None) -> list[int]:
    """The PR numbers whose sure stamp names thread tid in the repo with key repo (thread_of), lowest first."""
    return sorted(n for n in _stamps(home) if thread_of(repo, n, home=home, sure=True) == tid)


def _stamps(home: str | None) -> dict[int, list[Stamp]]:
    """{PR number: its stamps, oldest first}, the `unfiled` lines applied. Read again when the file changes."""
    return _read(home)[0]


def made(repo: str | None, address: str, home: str | None = None) -> list[Made]:
    """Every PR stamped in one repo, oldest first, with or without a thread: by the owner/name in its address (address,
    any case), the PR's own repo, so a PR opened with `--repo` elsewhere never counts here; else, for a stamp with no
    address, by the repo key it carries. A chat's PR to main names its chat by session ID and no thread."""
    want = address.lower()
    return [m for m in _read(home)[1] if ((m[2] or "").lower() == want if m[2] else m[1] == repo)]


def opened_in(address: str, number: int, home: str | None = None) -> set[str]:
    """The repo keys of the chats that opened PR number of the GitHub repo address (owner/name, any case): its
    `opened` stamps, the ones gh pr create made where Shabash saw. Never a `branch` or `line` stamp: those file a PR
    to a thread from a folder that read it, whoever opened it."""
    import re

    want, out = address.lower(), set()
    for m in _read(home)[2]:
        addr = re.match(ADDRESS, str(m.get("url") or ""))
        if m.get("how") == "opened" and m.get("number") == number and m.get("repo") and addr:
            if addr.group(1).lower() == want and int(addr.group(2)) == number:
                out.add(str(m["repo"]))
    return out


def _same(addr: re.Match[str] | None, said: object, x: Made) -> bool:
    """Whether an `unfiled` line (its address match, its raw repo) names the PR one of made's stamps is: by the
    owner/name in its address when it has one, else by its repo key (none: every repo's), as made counts stamps."""
    if addr is not None:
        return bool((x[2] or "").lower() == str(addr.group(1)).lower())
    return said in (None, x[1])


def _read(home: str | None) -> tuple[dict[int, list[Stamp]], list[Made], list[dict[str, object]]]:
    """The file's stamps both ways (_stamps, made), the `unfiled` lines applied, and its lines as written. Read again
    when the file changes."""
    import re

    p = path(home)
    try:
        st = own.stat(p)
    except OSError:  # no PR stamped yet
        return {}, [], []
    at = (p, st.st_mtime_ns, st.st_size)
    if _READ and _READ[0][0] == at:
        return _READ[0][1], _READ[0][2], _READ[0][3]
    out: dict[int, list[Stamp]] = {}
    prs: list[Made] = []
    with own.open_text(p, errors="ignore") as fh:
        lines = list(base.json_records(fh))
    for i, m in enumerate(lines):
        n, tid = m.get("number"), m.get("id")
        if not isinstance(n, int) or isinstance(n, bool):
            continue
        repo, said = base.text(m.get("repo")) or None, m.get("repo")
        addr = re.match(ADDRESS, str(m.get("url") or ""))
        if m.get("unfiled"):
            out[n] = [x for x in out.get(n, []) if said not in (None, x[0])]
            # a PR's own stamps: by its address when the line has one, else by its repo key, as made counts them
            if not (m.get("url") and (addr is None or int(addr.group(2)) != n)):  # unreadable: nothing sure
                prs = [(x[0], x[1], x[2], None if x[0] == n and _same(addr, said, x) else x[3], x[4]) for x in prs]
            continue
        sure, tid = (
            m.get("how") in HOWS,
            str(threadid.resolve(tid)) if isinstance(tid, str) and 0 < len(tid) <= ID_MAX else None,
        )
        if tid:
            out.setdefault(n, []).append((repo, tid, sure, i))
        if m.get("url") and (addr is None or int(addr.group(2)) != n):
            continue  # an address that can't be read, or names another number, says nothing sure of this PR
        prs.append((n, repo, addr.group(1) if addr else None, tid, str(m["sid"]) if m.get("sid") else None))
    _READ[:] = [(at, out, prs, lines)]
    return out, prs, lines


def of_chat(repo: str | None, sid: str, home: str | None = None) -> list[int]:
    """The PRs chat sid opened in the repo with key repo with no thread of their own (a chat's PR to main, an agent's
    it sent: stamped by its session ID), oldest first, the `unfiled` lines applied."""
    return [n for n, r, _, tid, s in _read(home)[1] if s == sid and not tid and r == repo]


def stamps_of(tid: str, home: str | None = None) -> list[dict[str, object]]:
    """Each stamp in force for a PR whose thread is tid (thread_of, in the stamp's own repo), as its line says it,
    oldest first: what an old thread moved into the record takes (oldthreads)."""
    lines = _read(home)[2]
    return [dict(lines[i]) for i in sorted(_in_force(home).get(tid, ()))]  # copies: the cache stays as read


# each thread's stamps in force, by the file's identity as _READ last read it (_in_force)
_IN_FORCE: list[tuple[tuple[str, int, int], dict[str, set[int]]]] = []


def _in_force(home: str | None) -> dict[str, set[int]]:
    """{thread: the lines of its stamps in force}: each stamp whose PR's thread (thread_of, in the stamp's own repo)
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
            if thread_of(r, n, home=home) == t:
                out.setdefault(t, set()).add(at)
    _IN_FORCE[:] = [(_READ[0][0], out)]
    return out


def thread_of(
    repo: str | None,
    number: object,
    among: Collection[str] | None = None,
    home: str | None = None,
    sure: bool = False,
) -> str | None:
    """The thread stamped last for PR number in the repo with key repo (a stamp with no repo counts for any), when it's
    one of among (the project's thread IDs) if given; sure: only a stamp that says how it was made. None when none is."""
    if not isinstance(number, int) or isinstance(number, bool):
        return None
    for r, t, s, _ in reversed(_stamps(home).get(number, [])):
        if r in (None, repo) and (among is None or t in among) and (s or not sure):
            return t
    return None


def of_pr(repo: str | None, pr: Mapping[str, object], home: str | None = None) -> str | None:
    """The thread a PR as gh listed it ({number, body}) is the work of: a sure stamp's for its number in repo, in the
    data folder home, else the ID line its description carries (threadid.in_pr), for a PR from before 6 Nov."""
    return thread_of(repo, pr.get("number"), home=home, sure=True) or threadid.in_pr(pr.get("body"))


def stamp(recs: Sequence[Mapping[str, object]], home: str | None = None, by: str | None = None) -> None:
    """Adds each record (number, url, repo, how, and id with task, or no_thread) as a line, all at once: several hooks
    and the app write here, one at a time. Each one that names its thread is also a `pr` line of that thread's own log
    (threadlog), made by `by`: the agent whose hook saw gh open it, else Shabash, which found it on GitHub."""
    if not recs:
        return
    base.append_lines(path(home), recs)
    import threadlog

    for r in recs:
        n = base.whole(r.get("number"))
        if n is not None and r.get("id"):
            threadlog.note(
                home or flags.home(),
                r["id"],
                {
                    "at": base.text(r.get("at")),
                    "by": by or threadlog.SHABASH,
                    "kind": "pr",
                    "number": n,
                    "url": base.maybe_text(r.get("url")),
                    "how": base.maybe_text(r.get("how")),
                    "sid": base.maybe_text(r.get("sid")),
                    "branch": base.maybe_text(r.get("branch")),
                    "repo": base.maybe_text(r.get("repo")),
                },
            )
