"""A thread keeps its commits after a rebase (Robin, 20 Nov: "make the whole app work super flawlessly for rebase").
Shabash knows a thread's commits by the ID each had when it was made: the hook's stamp in commit-marks.jsonl. A rebase
replays them under new IDs, so each stamped commit's copy is stamped too, with its original's chat, task and thread,
as one more line of commit-marks.jsonl whose copy_of names the original (stamp_copies). Every reader keeps matching
by ID; one that lists or counts a thread's commits takes each copy in its original's place (current).

A rebase is read from git's own record: a branch's reflog note of a rebase's end (MOVED), the branch's tip before it
and after. That move's own commits on each side are paired by patch id (what each changes, whatever its ID), as
git's cherry check pairs them; a commit the rebase dropped, or one whose change it altered (a conflict fixed), has no
copy. Seen right after Claude's rebasing step (after_tool) and at each refresh (a rebase run in Terminal). Imports only modules the hooks carry a copy of (mac/build.sh copies this one too)."""

from __future__ import annotations

import json, os, re
import flags, reads

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Iterable, Mapping

    import threadlog

    Move = tuple[str, str, str]  # one rebase of a branch: (the tip before, the tip after, the commit it replayed onto)

# git's notes on a branch's reflog where a rebase moved it: `rebase (finish): refs/heads/x onto <id>`, `rebase -i
# (finish): ...` (an older git's), a pull that rebased with its own words (`pull --rebase origin main (finish): ...`,
# `pull (finish): ...` where pull.rebase made it one), in git's words
MOVED = re.compile(r"^(rebase|pull)( [^(]*)? \(finish\)")
ONTO = re.compile(r" onto ([0-9a-f]{7,64})(:|$)")  # the commit it replayed onto, as each of those notes names it
MARKS = "commit-marks.jsonl"
LINES = ("added", "removed")  # a commit's lines each way, in its stamp and its thread's log line (counted)
# each rebase's pairs and the commits it dropped, by "<tip before> <tip after>": commits never change, so an answer git
# gave is kept for good (in the data folder, so a hook run doesn't pair again what an earlier one did), and one it
# didn't give is asked again next time. onto is read from the same note as the tip after, so never differs for one key
PAIRS = "rebase-pairs.json"
_PAIRED: dict[str, tuple[dict[str, str], list[str]]] = {}


class Unanswered(Exception):
    """git didn't answer by the caller's deadline (a hook's time): which copies there are can't be told."""


def _git(at: str, *args: str, stdin: str | None = None, deadline: float | None = None) -> str | None:
    """git's answer in the folder, or None when it fails or isn't allowed there. With a deadline (time.monotonic's), git
    has only the time left, and a git that doesn't answer in it raises Unanswered: a hook's caller tells "can't be
    told" from "no copy"."""
    import subprocess, time

    left = 10.0 if deadline is None else min(10.0, deadline - time.monotonic())
    if left <= 0:
        raise Unanswered()
    argv = [flags.program("git"), "-C", at, *args]
    try:
        if stdin is None:
            r = reads.run_captured(argv, "chat-tracking", timeout=left)
        else:
            r = reads.run_process(argv, "chat-tracking", input=stdin, capture_output=True, text=True, timeout=left)
    except (OSError, subprocess.TimeoutExpired):  # not answered: no copy found now, looked for again next time
        if deadline is not None:
            raise Unanswered() from None
        return None
    return r.stdout if r.returncode == 0 else None  # git's no (a folder that isn't a repo): no copy, as an answer


def counted(folder: str, sha: str, files: int | None = None) -> tuple[int, int] | None:
    """A commit's lines (added, removed) from `git diff-tree --numstat -z`, each file's `<added>\t<removed>\t<path>`,
    `-` for a binary file's, which git counts no lines in (Robin, 4 Dec: trust rule 1). None for one of more files
    than levers.LINES_COUNTED_FILES_AT_MOST, whose count would hold its hook past its budget (git takes about 0.08 ms a
    file), and where git gives no answer. files: how many files it changed, so a commit past that is never counted;
    not given only for a rebase's copy of a counted original (stamp_copies), whose files its original's count
    already bounded, so its one numstat is checked against the same cap after. A copy of an uncounted original is
    never counted."""
    import levers

    if files is not None and files > levers.LINES_COUNTED_FILES_AT_MOST:
        return None
    stat = _git(folder, "diff-tree", "--no-commit-id", "--numstat", "-r", "--root", "-z", sha)
    if stat is None:
        return None
    said = [p.split("\t")[:2] for p in stat.split("\0") if p.count("\t") >= 2]
    if len(said) > levers.LINES_COUNTED_FILES_AT_MOST:
        return None
    return sum(int(x[0]) for x in said if x[0].isdigit()), sum(int(x[1]) for x in said if x[1].isdigit())


def moves(
    at: str,
    branches: Iterable[str],
    logs: Mapping[str, list[tuple[str, str]]] | None = None,
    deadline: float | None = None,
) -> dict[str, list[Move]]:
    """{branch: [(the tip before, the tip after, the commit it replayed onto)]} for each rebase of each branch, from its
    reflog, oldest first; a branch with none left out. A rebase whose note names no onto is left out: its own commits
    can't be told from what it replayed them onto. logs: the branches' reflogs a caller already read ({refs/heads/<b>:
    [(commit, git's note)]}, newest first, as `git log -g` lists them), else read here in one git process for them all."""
    refs = [f"refs/heads/{b}" for b in branches]
    if not refs:
        return {}
    by_ref = {r: list(logs.get(r, [])) for r in refs} if logs is not None else _reflogs(at, refs, deadline)
    out: dict[str, list[Move]] = {}
    for ref, entries in by_ref.items():
        got = []
        for i, (sha, note) in enumerate(entries[:-1]):
            onto = ONTO.search(note) if MOVED.match(note) else None
            if onto:
                got.append((entries[i + 1][0], sha, onto.group(1)))
        if got:
            out[ref.removeprefix("refs/heads/")] = got[::-1]
    return out


def _reflogs(at: str, refs: list[str], deadline: float | None = None) -> dict[str, list[tuple[str, str]]]:
    """{ref: [(commit, git's note)]}, newest first: the refs' reflogs, in one git process."""
    fmt = "--format=%gD%x09%H%x09%gs"
    log = _git(at, "log", "-g", fmt, "--ignore-missing", *refs, "--", deadline=deadline) or ""
    by_ref: dict[str, list[tuple[str, str]]] = {}
    for line in log.splitlines():
        sel, _, rest = line.partition("\t")
        sha, _, note = rest.partition("\t")
        by_ref.setdefault(sel.rpartition("@{")[0], []).append((sha, note))
    return by_ref


def pairs(at: str, move: Move, deadline: float | None = None) -> tuple[dict[str, str], set[str]]:
    """({a commit only before the move: its copy after it}, the commits only before it that have none: dropped),
    paired by patch id. A patch id two commits on one side share pairs neither: which is which can't be told. ({},
    set()) when git can't say now, asked again next time."""
    key = f"{move[0]} {move[1]}"
    if not _PAIRED:
        _PAIRED.update(_kept())
    if key not in _PAIRED:
        got = _paired(at, move, deadline)
        if got is None:
            return {}, set()
        _PAIRED[key] = (got[0], sorted(got[1]))
        _keep()
    got_pairs, gone = _PAIRED[key]
    return got_pairs, set(gone)


def _kept() -> dict[str, tuple[dict[str, str], list[str]]]:
    """The pairs kept in the data folder (_keep), {} when there are none or the file can't be read."""
    import own

    try:
        with own.open_text(os.path.join(flags.home(), PAIRS)) as fh:
            d = json.load(fh)
    except (OSError, ValueError):  # none kept yet, or cut short as it was written: paired again
        return {}
    ok = isinstance(d, dict)
    return {k: (v[0], v[1]) for k, v in d.items() if isinstance(v, list) and len(v) == 2} if ok else {}


def _keep() -> None:
    import own

    own.write_json(os.path.join(flags.home(), PAIRS), {k: [v[0], v[1]] for k, v in _PAIRED.items()})


def _paired(at: str, move: Move, deadline: float | None = None) -> tuple[dict[str, str], set[str]] | None:
    """The move's own commits on each side (before's that after lacks; after's above onto), paired by patch id."""
    before, after, onto = move
    old = _git(at, "rev-list", "--no-merges", before, f"^{after}", f"^{onto}", "--", deadline=deadline)
    new = _git(at, "rev-list", "--no-merges", after, f"^{before}", f"^{onto}", "--", deadline=deadline)
    if old is None or new is None:
        return None
    if not new.split():
        return {}, set(old.split())  # every commit of its own dropped
    ids: dict[str, str] = {}
    for side in (old.split(), new.split()):
        text = "\n".join(side) + "\n"
        log = _git(
            at, "log", "--stdin", "--no-walk=unsorted", "-p", "--format=commit %H", stdin=text, deadline=deadline
        )
        pids = _git(at, "patch-id", "--stable", stdin=log, deadline=deadline) if log else None
        if pids is None:
            return None
        for line in pids.splitlines():
            pid, _, c = line.partition(" ")
            ids[c] = pid
    olds, news = _by_id(old.split(), ids), _by_id(new.split(), ids)
    paired = {o[0]: news[pid][0] for pid, o in olds.items() if len(o) == 1 and len(news.get(pid, [])) == 1}
    return paired, set(old.split()) - set(paired)


def _by_id(commits: list[str], ids: Mapping[str, str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for c in commits:
        if ids.get(c):  # a commit that changes nothing has no patch id: never paired
            out.setdefault(ids[c], []).append(c)
    return out


def copies(
    at: str,
    branches: Iterable[str],
    logs: Mapping[str, list[tuple[str, str]]] | None = None,
    deadline: float | None = None,
) -> dict[str, dict[str, str]]:
    """{branch: {a commit: its copy now}} across every rebase of each branch its reflog records (moves; logs as there),
    a copy rebased again followed from its first original to its newest; a branch with none left out. Only the branch's own rebases: another
    branch's rebase that replays one of its commits (a branch made from it) makes that branch's copy, never this one's.
    No git process for a branch never rebased, once the reflogs are read. deadline: as _git's."""
    mv_of = moves(at, branches, logs, deadline)
    return {b: got for b, mv in mv_of.items() for got in [_followed(at, mv, deadline)] if got}


def newest(step: Mapping[str, str]) -> dict[str, str]:
    """{an original: its newest copy} from {a commit: the copy one rebase made of it}: a copy rebased again is followed
    from its first original to its newest, and is no original of its own; a loop of copies stops where it comes back."""
    out = {}
    made = set(step.values())
    for old in step:
        if old in made:
            continue
        now, seen = step[old], {old}
        while now in step and now not in seen:
            seen.add(now)
            now = step[now]
        out[old] = now
    return out


def _followed(at: str, mv: list[Move], deadline: float | None = None) -> dict[str, str]:
    """{a commit: its copy after the last of these rebases (one branch's moves, oldest first)}, for each commit no
    rebase made: a copy rebased again is followed from its first original to its newest."""
    step: dict[str, str] = {}
    dropped: set[str] = set()
    for move in mv:
        got, gone = pairs(at, move, deadline)
        step.update(got)
        dropped |= gone
    # a copy a later rebase dropped is left out: its change reached the branch another way
    return {old: now for old, now in newest(step).items() if now not in dropped}


def copy_on(
    at: str, branches: Iterable[str], sha: object, kept: dict[str, dict[str, str]], deadline: float | None = None
) -> str | None:
    """The copy of commit sha that one of these branches' own rebases made, or None: what "this branch holds that
    commit" asks once a rebase replayed it under a new ID (another thread's PR it's built on). kept: the branches'
    copies, read of git once for a caller's questions. With a deadline, Unanswered when git doesn't answer in time."""
    if not isinstance(sha, str) or not sha:
        return None
    want = [b for b in branches if b and b not in kept]
    if want:
        got = copies(at, want, deadline=deadline)
        kept.update({b: got.get(b, {}) for b in want})
    return next((kept[b][sha] for b in branches if b and sha in kept.get(b, {})), None)


def branches_at(at: str, commit: object, deadline: float | None = None) -> list[str]:
    """This Mac's branches whose tip is commit (a PR's head as GitHub has it), however each was named when pushed."""
    if not isinstance(commit, str) or not commit:
        return []
    out = _git(
        at, "for-each-ref", f"--points-at={commit}", "--format=%(refname:short)", "refs/heads", deadline=deadline
    )
    return (out or "").split()


def stamp_copies(home: str, folders: Iterable[str] | None = None) -> int:
    """Stamps each stamped commit's rebased copy, on the branch it was stamped on, with the stamp in force for the
    original (its last: a commit stamped again for another thread is that thread's, one taken back with `unfiled` is
    no thread's), as copy_of the original, once. With folders, only the stamps made in the repos they're in (a step's
    own); else every stamp's. How many copies it stamped."""
    path = os.path.join(home, MARKS)
    marks = stamps(home)
    if not marks:
        return 0
    stamped = {str(m.get("sha")) for m in marks}
    keys: dict[str, str | None] = {}  # each folder's repo, by its git folder (_repo)
    want = {_repo(f, keys) for f in folders} - {None} if folders is not None else None
    by_repo: dict[str, tuple[str, set[str]]] = {}  # each repo's folder to ask git in, and its stamped branches
    todo: list[tuple[dict[str, object], str, str, str]] = []  # (stamp, its repo, its commit, its branch)
    last = {str(m.get("sha")): m for m in marks}  # each commit's stamp in force: the last line for it
    for m in last.values():
        cwd, sha, branch = m.get("cwd"), m.get("sha"), m.get("branch")
        if not isinstance(cwd, str) or not isinstance(sha, str) or not isinstance(branch, str) or m.get("unfiled"):
            continue  # taken back, or a stamp with no branch: no rebase of it can be told
        key = _repo(cwd, keys)
        if key is None or (want is not None and key not in want):
            continue
        by_repo.setdefault(key, (cwd, set()))[1].add(branch)
        todo.append((m, key, sha, branch))
    # each repo's branches' copies, asked of git once for all its branches and work copies
    found = {key: copies(cwd, branches) for key, (cwd, branches) in by_repo.items()}
    lines = []
    for m, key, sha, branch in todo:
        new = found[key].get(branch, {}).get(sha)
        if new and new not in stamped:
            stamped.add(new)
            # a typed thread's stamp (commit_asks): its copy names no ask, is never work outside the plan and is
            # brought, as commit_asks stamps a commit git's reflog says is copied; its lines are counted again, since
            # a conflict resolved on the way can change them (its original's are a merge's when it had none)
            drop = ("copy_of", "ask", "touches", "outside", "brought", *LINES)
            kept = {k: v for k, v in m.items() if k not in drop}
            typed: dict[str, object] = {"outside": False, "brought": True} if "outside" in m else {}
            got = counted(by_repo[key][0], new) if typed and "added" in m else None
            typed.update(dict(zip(LINES, got)) if got else {})
            lines.append({**kept, "sha": new, "copy_of": sha, **typed})
    if lines:
        with open(path, "a") as fh:
            fh.write("".join(json.dumps(line) + "\n" for line in lines))
        log_copies(home, lines)
    return len(lines)


def log_copies(home: str, lines: list[dict[str, object]]) -> None:
    """Each copy just stamped for a thread, as a `commit` line of that thread's own log (threadlog) that names the
    commit it replaces (copy_of), by Shabash: git's reflog told it, whoever rebased. So the thread read from its log
    alone lists the commit by its copy's ID, in its original's place (threadlog.rebuilt). Each typed thread's three
    files are then written again from its log (threadfiles.write), so a step done on the original reads re-run."""
    import threadfiles, threadlog
    from base import maybe_text, text

    for m in lines:
        threadlog.note(
            home,
            m.get("id"),
            {
                "by": threadlog.SHABASH,
                "kind": "commit",
                "sha": text(m.get("sha")),
                "copy_of": text(m.get("copy_of")),
                "subject": text(m.get("subject")),
                "sid": maybe_text(m.get("sid")),
                "branch": maybe_text(m.get("branch")),
                "repo": maybe_text(m.get("repo")),
                **({"outside": False, "brought": True} if m.get("outside") is False else {}),
                **lines_of(m),
            },
        )
    for tid in {m.get("id") for m in lines}:
        if isinstance(tid, str) and threadlog.path(home, tid):
            threadfiles.write(home, tid)


def lines_of(m: Mapping[str, object]) -> threadlog.Event:
    """A commit's stamp's lines each way (LINES) for its log line, when it has both."""
    added, removed = m.get("added"), m.get("removed")
    return {"added": added, "removed": removed} if type(added) is int and type(removed) is int else {}


def _repo(cwd: str, keys: dict[str, str | None]) -> str | None:
    """The repo a folder is in, by its git folder (a repo's branches and their reflogs are the same from each of its
    work copies), kept in keys; None where git may not run (rule 1) or the folder is gone."""
    import gitplace

    if cwd not in keys:
        if not flags.ticked(cwd, "chat-tracking") or not reads.at(cwd, "chat-tracking").isdir():
            keys[cwd] = None
        else:
            found = gitplace.find(cwd, "chat-tracking")  # git's own files: which repo, with no process
            keys[cwd] = found[2] if found else cwd
    return keys[cwd]


def stamped_copies(marks: Iterable[Mapping[str, object]]) -> dict[str, str]:
    """{a stamped commit: its newest stamped copy} from the stamps' copy_of lines (stamp_copies), a copy stamped again
    followed to its newest."""
    return newest({str(m["copy_of"]): str(m.get("sha")) for m in marks if isinstance(m.get("copy_of"), str)})


def current(marks: Iterable[Mapping[str, object]]) -> list[Mapping[str, object]]:
    """The stamps as a thread's commits are now: each original's newest copy in its place (its stamp, the copy's ID),
    in the order the originals were stamped."""
    marks = list(marks)
    newest = stamped_copies(marks)
    by_sha = {str(m.get("sha")): m for m in marks if isinstance(m.get("copy_of"), str)}
    return [by_sha.get(newest.get(str(m.get("sha")), ""), m) for m in marks if not isinstance(m.get("copy_of"), str)]


def current_stamps(home: str) -> list[Mapping[str, object]]:
    """The commits stamped in commit-marks.jsonl as they are now (current), each with its task (chat_marks.jsonl)."""
    import chat_marks

    return current(chat_marks.jsonl(os.path.join(home, MARKS)))


def stamps(home: str) -> list[dict[str, object]]:
    """Every line of commit-marks.jsonl, in order, the lines a stamp was taken back by included; [] when none is
    stamped yet. A line cut short is left out."""
    import own

    path = os.path.join(home, MARKS)
    try:
        with own.open_text(path) as fh:
            return [d for d in (_line(x) for x in fh) if d]
    except OSError:  # no commit stamped yet
        return []


def _line(text: str) -> dict[str, object] | None:
    try:
        d = json.loads(text)
    except ValueError:  # a line cut short as it was written: not a stamp
        return None
    return d if isinstance(d, dict) else None
