"""Keep a task's commits known after a rebase, so every part of the app works the same after one.

Shabash knows a thread's commits by the ID each had when it was made: the hook's stamp in commit-marks.jsonl. A rebase
replays them under new IDs, so each stamped commit's copy is stamped too, with its original's chat, task and thread,
as one more line of commit-marks.jsonl whose copy_of names the original (stamp_copies). Every reader keeps matching by
ID; one that lists or counts a thread's commits takes each copy in its original's place (list_current_stamps).

A rebase is read from git's own record: a branch's reflog note of a rebase's end (MOVED), the branch's tip before it
and after. That move's own commits on each side are paired by patch id (what each changes, whatever its ID), as
git's cherry check pairs them; a commit the rebase dropped, or one whose change it altered (a conflict fixed), has no
copy. Seen right after Claude's rebasing step (after_tool) and at each refresh (a rebase run in Terminal). Imports only modules the hooks carry a copy of (mac/build.sh copies this one too).
"""

from __future__ import annotations

import json, os, re, subprocess, time
import base, commitmarks, flags, gitplace, levers, own, programpaths, programruns, reads, logshapes, threadlog

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Iterable, Mapping

    Move = tuple[str, str, str]  # one rebase of a branch: (the tip before, the tip after, the commit it replayed onto)

# git's notes on a branch's reflog where a rebase moved it: `rebase (finish): refs/heads/x onto <id>`, `rebase -i
# (finish): ...` (an older git's), a pull that rebased with its own words (`pull --rebase origin main (finish): ...`,
# `pull (finish): ...` where pull.rebase made it one), in git's words
MOVED = re.compile(r"^(rebase|pull)( [^(]*)? \(finish\)")
ONTO = re.compile(r" onto ([0-9a-f]{7,64})(:|$)")  # the commit it replayed onto, as each of those notes names it
LINES = ("added", "removed")  # a commit's lines each way, in its stamp and its thread's log line (count_commit_lines)
# each rebase's pairs and the commits it dropped, by "<tip before> <tip after>": commits never change, so an answer git
# gave is kept for good (in the data folder, so a hook run doesn't pair again what an earlier one did), and one it
# didn't give is asked again next time. onto is read from the same note as the tip after, so never differs for one key
PAIRS = "rebase-pairs.json"
_PAIRED: dict[str, tuple[dict[str, str], list[str]]] = {}
# `git log`'s diff with every setting that changes it fixed, so a commit's patch id and file key are the same whatever
# the person's git config or attributes (githistory's ids and file keys, and a rebase's pairs here): diff.renames,
# diff.algorithm, diff.context, diff.interHunkContext, diff.suppressBlankEmpty, diff.noprefix, diff.submodule,
# core.abbrev, core.quotePath, textconv drivers, a `-diff` or `binary` attribute (--text diffs every file as text),
# signatures
FIXED_CONFIG = ("-c", "core.quotePath=true", "-c", "diff.suppressBlankEmpty=false")
FIXED_DIFF = (
    "--no-renames",
    "--full-index",
    "--no-textconv",
    "--no-ext-diff",
    "--no-color",
    "--text",
    "--diff-algorithm=myers",
    "-U3",
    "--inter-hunk-context=0",
    "--submodule=short",
    "--src-prefix=a/",
    "--dst-prefix=b/",
    "--no-show-signature",
)


REPOS_AT_ONCE = 8  # how many repos' reflogs are read side by side, as gitidentity reads folders


class Unanswered(Exception):
    """Raised when git doesn't answer in time, so which copies there are can't be told.

    The time is the caller's deadline (a hook's time).
    """


def _git(at: str, *args: str, stdin: str | None = None, deadline: float | None = None) -> str | None:
    """Return git's answer in a folder, or None when it fails or isn't allowed there.

    With a deadline (time.monotonic's), git has only the time left, and a git that doesn't answer in it raises
    Unanswered: a hook's caller tells "can't be told" from "no copy".
    """

    left = 10.0 if deadline is None else min(10.0, deadline - time.monotonic())
    if left <= 0:
        raise Unanswered()
    argv = [programpaths.require_program("git"), "-C", at, *args]
    try:
        # read as bytes and decoded here: a commit's diff needn't be UTF-8, and text mode turns a lone carriage return
        # into a line end, which cuts a binary file's diff short and gives two different commits one patch id
        said = None if stdin is None else stdin.encode("utf-8", "surrogateescape")
        r = programruns.run_process(argv, "chat-tracking", input=said, capture_output=True, timeout=left)
    except (OSError, subprocess.TimeoutExpired):  # not answered: no copy found now, looked for again next time
        if deadline is not None:
            raise Unanswered() from None
        return None
    out = r.stdout.decode("utf-8", "surrogateescape")
    return out if r.returncode == 0 else None  # git's no (a folder that isn't a repo): no copy, as an answer


def count_commit_lines(folder: str, sha: str, files: int | None = None) -> tuple[int, int] | None:
    """Count the lines a commit added and removed, or None when it's too big or git gives no answer.

    They come from `git diff-tree --numstat -z`, each file's `<added>\\t<removed>\\t<path>`, `-` for a binary file's,
    which git counts no lines in (trust rule 1). Too big is more files than levers.LINES_COUNTED_FILES_AT_MOST, whose
    count would hold its hook past its budget (git takes about 0.08 ms a file).

    Files: how many files it changed, so a commit past that is never counted; not given only for a rebase's copy of a
    counted original (stamp_copies), whose files its original's count already bounded, so its one numstat is checked
    against the same cap after. A copy of an uncounted original is never counted.
    """

    if files is not None and files > levers.LINES_COUNTED_FILES_AT_MOST:
        return None
    stat = _git(folder, "diff-tree", "--no-commit-id", "--numstat", "-r", "--root", "-z", sha)
    if stat is None:
        return None
    said = [p.split("\t")[:2] for p in stat.split("\0") if p.count("\t") >= 2]
    if len(said) > levers.LINES_COUNTED_FILES_AT_MOST:
        return None
    return sum(int(x[0]) for x in said if x[0].isdigit()), sum(int(x[1]) for x in said if x[1].isdigit())


def list_rebases(
    at: str,
    branches: Iterable[str],
    logs: Mapping[str, list[tuple[str, str]]] | None = None,
    deadline: float | None = None,
) -> dict[str, list[Move]]:
    """List each branch's rebases, oldest first, from its reflog.

    It gives {branch: [(the tip before, the tip after, the commit it replayed onto)]}; a branch with none is left out.

    A rebase whose note names no onto is left out: its own commits can't be told from what it replayed them onto.
    logs: the branches' reflogs a caller already read ({refs/heads/<b>: [(commit, git's note)]}, newest first, as `git
    log -g` lists them), else read here in one git process for them all.
    """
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
    """Read several refs' reflogs in one git process, newest first.

    It gives {ref: [(commit, git's note)]}.
    """
    fmt = "--format=%gD%x09%H%x09%gs"
    log = _git(at, "log", "-g", fmt, "--ignore-missing", *refs, "--", deadline=deadline) or ""
    by_ref: dict[str, list[tuple[str, str]]] = {}
    for line in log.splitlines():
        sel, _, rest = line.partition("\t")
        sha, _, note = rest.partition("\t")
        by_ref.setdefault(sel.rpartition("@{")[0], []).append((sha, note))
    return by_ref


def _reflogs_of_repos(repos: list[tuple[str, set[str]]]) -> list[dict[str, list[tuple[str, str]]]]:
    """Read the reflogs of several repos' branches side by side, in the order the repos are given.

    Each repo is a folder in it and its branches. A git waits on the disk, so side by side they take about as long as
    the slowest.
    """

    def read(repo: tuple[str, set[str]]) -> dict[str, list[tuple[str, str]]]:
        return _reflogs(repo[0], [f"refs/heads/{b}" for b in repo[1]])

    if len(repos) < 2:  # a hook's one repo: no threads to load or start
        return [read(r) for r in repos]
    from concurrent.futures import ThreadPoolExecutor  # lazy: start-up

    with ThreadPoolExecutor(min(REPOS_AT_ONCE, len(repos))) as ex:
        return list(ex.map(read, repos))


def pair_commits(at: str, move: Move, deadline: float | None = None) -> tuple[dict[str, str], set[str]]:
    """Pair each commit a rebase replayed with its copy, and list those it dropped.

    It gives ({a commit only before the move: its copy after it}, the commits only before it that have none: dropped),
    paired by patch id.

    A patch id two commits on one side share pairs neither: which is which can't be told. ({}, set()) when git can't
    say now, asked again next time.
    """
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
    """Return the commit pairs kept in the data folder, or none when the file isn't there or can't be read.

    _keep writes them. With none it's {}.
    """

    try:
        with own.open_text(os.path.join(flags.find_data_home(), PAIRS)) as fh:
            d = json.load(fh)
    except (OSError, ValueError):  # none kept yet, or cut short as it was written: paired again
        return {}
    ok = isinstance(d, dict)
    return {k: (v[0], v[1]) for k, v in d.items() if isinstance(v, list) and len(v) == 2} if ok else {}


def _keep() -> None:
    """Save the commit pairs in the data folder.

    From a copy: a build reads repos side by side, and another repo's thread may add its pairs meanwhile.
    """
    kept = {k: [v[0], v[1]] for k, v in _PAIRED.copy().items()}
    own.write_json(os.path.join(flags.find_data_home(), PAIRS), kept)


def _paired(at: str, move: Move, deadline: float | None = None) -> tuple[dict[str, str], set[str]] | None:
    """Ask git to pair a rebase's commits with their copies, or return None when it doesn't answer.

    They're the move's own commits on each side (before's that after lacks; after's above onto), paired by patch id.
    """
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
        ask = [*FIXED_CONFIG, "log", "--stdin", "--no-walk=unsorted", "-p", "--format=commit %H", *FIXED_DIFF]
        log = _git(at, *ask, stdin=text, deadline=deadline)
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


def map_copies(
    at: str,
    branches: Iterable[str],
    logs: Mapping[str, list[tuple[str, str]]] | None = None,
    deadline: float | None = None,
) -> dict[str, dict[str, str]]:
    """Map each rebased commit to its copy now, for each branch that has any.

    It gives {branch: {a commit: its copy now}} across every rebase of each branch its reflog records (list_rebases;
    logs as there), a copy rebased again followed from its first original to its newest; a branch with none left out.

    Only the branch's own rebases: another branch's rebase that replays one of its commits (a branch made from it)
    makes that branch's copy, never this one's. No git process for a branch never rebased, once the reflogs are read.
    deadline: as _git's.
    """
    mv_of = list_rebases(at, branches, logs, deadline)
    return {b: got for b, mv in mv_of.items() for got in [_followed(at, mv, deadline)] if got}


def map_newest_copies(step: Mapping[str, str]) -> dict[str, str]:
    """Map each original commit to its newest copy, following one that was rebased again.

    It gives {an original: its newest copy} from {a commit: the copy one rebase made of it}. A copy rebased again is
    no original of its own; a loop of copies stops where it comes back.
    """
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
    """Map each commit no rebase made to its copy after the last of one branch's rebases.

    mv is the branch's moves, oldest first.

    A copy rebased again is followed from its first original to its newest.
    """
    step: dict[str, str] = {}
    dropped: set[str] = set()
    for move in mv:
        got, gone = pair_commits(at, move, deadline)
        step.update(got)
        dropped |= gone
    # a copy a later rebase dropped is left out: its change reached the branch another way
    return {old: now for old, now in map_newest_copies(step).items() if now not in dropped}


def copy_on(
    at: str, branches: Iterable[str], sha: object, kept: dict[str, dict[str, str]], deadline: float | None = None
) -> str | None:
    """Return the copy of a commit that one of these branches' own rebases made, or None.

    What "this branch holds that commit" asks once a rebase replayed it under a new ID (another thread's PR it's built
    on). kept: the branches' copies, read of git once for a caller's questions. With a deadline, Unanswered when git
    doesn't answer in time.
    """
    if not isinstance(sha, str) or not sha:
        return None
    want = [b for b in branches if b and b not in kept]
    if want:
        got = map_copies(at, want, deadline=deadline)
        kept.update({b: got.get(b, {}) for b in want})
    return next((kept[b][sha] for b in branches if b and sha in kept.get(b, {})), None)


def branches_at(at: str, commit: object, deadline: float | None = None) -> list[str]:
    """List this Mac's branches whose tip is a given commit, however each was named when pushed.

    The commit is a PR's head as GitHub has it.
    """
    if not isinstance(commit, str) or not commit:
        return []
    out = _git(
        at, "for-each-ref", f"--points-at={commit}", "--format=%(refname:lstrip=2)", "refs/heads", deadline=deadline
    )
    return (out or "").split()


def stamp_copies(home: str, folders: Iterable[str] | None = None) -> int:
    """Stamp each stamped commit's rebased copy as its original is, and return how many it stamped.

    Each copy is stamped once, on the branch its original was stamped on, as copy_of the original, with the stamp in
    force for the original (its last: a commit stamped again for another thread is that thread's, one taken back with
    `unfiled` is no thread's). With folders, only the stamps made in the repos they're in (a step's own); else every
    stamp's.

    A refresh and a hook can see one rebase at once: git is asked with no lock held, then the stamps are read again
    and the copies' written under the file's lock, so one the other stamped meanwhile is left (own.held: past
    levers.HOOK_FILE_WAIT_SECONDS it raises, with nothing written).
    """
    path = os.path.join(home, commitmarks.FILE)
    marks = commitmarks.read_stamps(home)
    if not marks:
        return 0
    stamped = {str(m.get("sha")) for m in marks}
    keys: dict[str, str | None] = {}  # each folder's repo, by its git folder (_repo)
    want = {_repo(f, keys) for f in folders} - {None} if folders is not None else None
    by_repo: dict[str, tuple[str, set[str]]] = {}  # each repo's folder to ask git in, and its stamped branches
    todo: list[tuple[Mapping[str, object], str, str, str]] = []  # (stamp, its repo, its commit, its branch)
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
    logs = _reflogs_of_repos(list(by_repo.values()))
    found = {key: map_copies(cwd, branches, log) for (key, (cwd, branches)), log in zip(by_repo.items(), logs)}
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
            got = count_commit_lines(by_repo[key][0], new) if typed and "added" in m else None
            typed.update(dict(zip(LINES, got)) if got else {})
            lines.append({**kept, "sha": new, "copy_of": sha, **typed})
    if not lines:
        return 0
    with own.held(path + ".lock", levers.HOOK_FILE_WAIT_SECONDS):
        already = {m.get("sha") for m in commitmarks.read_stamps(home)}
        lines = [line for line in lines if line["sha"] not in already]
        base.append_lines(path, lines)
    log_copies(home, lines)
    return len(lines)


def log_copies(home: str, lines: list[dict[str, object]]) -> None:
    """Write each copy just stamped for a task into that task's own log, naming the commit it replaces.

    It's a `commit` line of the thread's log (threadlog) with copy_of, by Shabash: git's reflog told it, whoever
    rebased.

    So the thread read from its log alone lists the commit by its copy's ID, in its original's place
    (threadrecord.fold_events). Each typed thread's three files are then written again from its log
    (threadfiles.write_files), so a step done on the original reads re-run.
    """
    import threadfiles  # lazy: start-up

    for m in lines:
        threadlog.note_event(
            home,
            m.get("id"),
            {
                "by": logshapes.SHABASH,
                "kind": "commit",
                "sha": base.ensure_text(m.get("sha")),
                "copy_of": base.ensure_text(m.get("copy_of")),
                "subject": base.ensure_text(m.get("subject")),
                "sid": base.maybe_text(m.get("sid")),
                "branch": base.maybe_text(m.get("branch")),
                "repo": base.maybe_text(m.get("repo")),
                **({"outside": False, "brought": True} if m.get("outside") is False else {}),
                **lines_of(m),
            },
        )
    for tid in {m.get("id") for m in lines}:
        if isinstance(tid, str) and threadlog.build_log_path(home, tid):
            threadfiles.write_files(home, tid)


def lines_of(m: Mapping[str, object]) -> logshapes.Event:
    """Return the lines added and removed on a commit's stamp, for its log line.

    They're the stamp's LINES, when it has both; else nothing.
    """
    added, removed = m.get("added"), m.get("removed")
    return {"added": added, "removed": removed} if type(added) is int and type(removed) is int else {}


def _repo(cwd: str, keys: dict[str, str | None]) -> str | None:
    """Return the git folder of the repo a folder is in, or None where git may not run or it's gone.

    It's the git folder since a repo's branches and their reflogs are the same from each of its work copies. The
    answer is kept in keys. Where git may not run is rule 1's.
    """

    if cwd not in keys:
        if not flags.is_folder_ticked(cwd, "chat-tracking") or not reads.at(cwd, "chat-tracking").isdir():
            keys[cwd] = None
        else:
            # git's own files say which repo, with no process
            keys[cwd] = gitplace.find_repo_dir(cwd, "chat-tracking") or cwd
    return keys[cwd]


def stamped_copies(marks: Iterable[Mapping[str, object]]) -> dict[str, str]:
    """Map each stamped commit to its newest stamped copy.

    It goes by the stamps' copy_of lines (stamp_copies), a copy stamped again followed to its newest.
    """
    return map_newest_copies({str(m["copy_of"]): str(m.get("sha")) for m in marks if isinstance(m.get("copy_of"), str)})


def list_current_stamps(marks: Iterable[Mapping[str, object]]) -> list[Mapping[str, object]]:
    """List the stamps as a task's commits are now, each original's newest copy in its place.

    The copy's own stamp, with its ID, stands in, in the order the originals were stamped.
    """
    marks = list(marks)
    newest = stamped_copies(marks)
    by_sha = {str(m.get("sha")): m for m in marks if isinstance(m.get("copy_of"), str)}
    return [by_sha.get(newest.get(str(m.get("sha")), ""), m) for m in marks if not isinstance(m.get("copy_of"), str)]
