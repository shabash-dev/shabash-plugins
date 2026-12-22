"""Record which of a typed thread's steps a commit changed.

An ask here is a step of the work (records_task.Ask), never the person's typed messages (asks.py). Which asks a
commit changed (docs/THREAD-RECORD.md step 3) is kept with the commit's stamp (commit-marks.jsonl) and its line in
the thread's log:

  ask      the ask last started in the commit's chat (a `started` line)
  touches  the asks whose plan folders hold a file the commit changed (`git diff-tree --raw`); the files' names
           are compared and never kept
  outside  it changed a file in no ask's folders; never, while no ask has a folder (no plan yet: there is nothing to
           be outside of)

In a thread with several repos an ask's folder is `<the repo's folder name>/<path>` (the rule the plan is saved by),
and a commit touches an ask only through a folder of the commit's own repo.

  brought  a merge commit, or one carried or copied from another (a cherry-pick, a rebase): it names no ask and is
           never outside, since bringing the default branch in isn't work outside the plan, and the record never asks
           which ask it counts for (threadrecord.fold_events's undecided)

  added    the lines it added and removed, from `git diff-tree --numstat` (trust rule 1), a binary
  removed  file's counted as none, as git counts none; never for a merge, which git gives no lines for against one
           parent, nor for one of more files than are counted (rewrites.count_commit_lines). A rebase's copy is counted
           again when it's stamped (rewrites.stamp_copies), since a conflict resolved on the way can change it

A commit line the log missed (its lock held, a full disk) is written from the stamp at the thread's next log write
(made_good), so an ask whose check passed before that commit reads re-run, never done on the older result.

Imports only what the hooks carry, so they carry a copy (plugin/hooks/commit_asks.py, mac/build.sh)."""

from __future__ import annotations

import json, os

import base, own, programpaths, programruns, threadid, logshapes, threadlog, threadrecord

TYPE_CHECKING = False  # never true when it runs: the hooks carry this file and load no typing
if TYPE_CHECKING:
    from typing import Callable, Collection, Mapping, Optional, Tuple

    # what a commit of a typed thread changed, for a pass to be carried to it (check_runs.carry_passes): the repo's top, the
    # commit's one parent, the files it changed, each by its path from the top, and whether a pass may be carried to
    # it at all (not when it changes a submodule)
    Changed = Tuple[str, str, list[str], bool]
    Asks = Tuple[logshapes.Event, Optional[Changed]]  # a commit's FIELDS, and what it changed

# what a typed thread's commit has more, in its stamp and its log line
FIELDS = ("ask", "touches", "outside", "brought")


def read_git(folder: str, *args: str) -> str | None:
    """Run git in a folder and return what it printed, or None when it failed.

    Recorded as the commit stamps' reads are (chat-tracking).
    """

    r = programruns.run_captured([programpaths.require_program("git"), "-C", folder, *args], "chat-tracking", timeout=3)
    return None if r.returncode else r.stdout


def _within(name: str, folder: str) -> bool:
    """Whether a changed file is the folder or file a plan declared, or inside it.

    name is the file's path from the repo's top.
    """
    at = os.path.normpath(folder)
    return at == "." or (not os.path.isabs(at) and os.path.commonpath([at, name]) == at)


def _here(folder: str, top: str, several: bool) -> str | None:
    """Turn a folder a plan declared into a path from the repo's top, or None for another repo's.

    top is the repo's top. several: the thread has more than one repo, so the folder starts with its repo's
    folder name.
    """
    if os.path.isabs(folder):
        return os.path.relpath(folder, top)
    if not several:
        return folder
    repo, _, rest = os.path.normpath(folder).partition(os.sep)
    return (rest or ".") if repo == os.path.basename(top) else None


def read_commit_fields(home: str, tid: str | None, sid: str, folder: str | None, sha: str, carried: bool) -> Asks:
    """Read which of a task's steps a commit was for and touched, and what it changed.

    Gives (the commit's FIELDS for the thread tid it's stamped for, with the lines it added and removed, a field
    with nothing to say left out; what it changed, for a pass to be carried to it). ({}, None) for a thread that
    isn't typed, and where git can't say (folder: where git may be asked about the commit, None where it may
    not); no Changed for a merge, a root commit or one carried (git's reflog says it brings another commit's
    work: commit_stamps.carried), which no pass is carried to. Raises OSError (git, or a log that can't be read).
    """
    events = threadlog.read_events(home, tid) if tid else []
    if not folder or not logshapes.is_typed(events):
        return {}, None
    parents = read_git(folder, "rev-list", "--parents", "-n", "1", sha)
    raw = read_git(folder, "diff-tree", "--no-commit-id", "--raw", "-r", "--root", "-z", sha)
    top = (read_git(folder, "rev-parse", "--show-toplevel") or "").strip()
    if parents is None or raw is None or not top:
        return {}, None
    if len(parents.split()) > 2:
        return {"outside": False, "brought": True}, None
    import rewrites  # lazy: start-up

    changed, gitlink = _files(raw)
    got = rewrites.count_commit_lines(folder, sha, len(changed))
    lines: logshapes.Event = {"added": got[0], "removed": got[1]} if got else {}
    if carried:
        return {"outside": False, "brought": True, **lines}, None
    record = threadrecord.fold_events(events)
    said = {ask: part.get("folders", []) for ask, part in ((record["plan"] or {}).get("asks", {})).items()}
    several = len(record["repos"]) > 1
    declared = {
        ask: [h for h in (_here(f, top, several) for f in among) if h is not None] for ask, among in said.items()
    }
    hit = {ask for ask, among in declared.items() if any(_within(n, f) for n in changed for f in among)}
    covered = [f for among in declared.values() for f in among]
    started = [e["ask"] for e in events if e["kind"] == "started" and e.get("sid") == sid]
    out: logshapes.Event = {
        "touches": sorted(hit, key=lambda i: logshapes.parse_number(i, "R") or 0),
        "outside": any(said.values()) and any(not any(_within(n, f) for f in covered) for n in changed),
        **lines,
    }
    if started:
        out["ask"] = started[-1]
    one = parents.split()[1:]
    return out, ((top, one[0], changed, not gitlink) if one else None)


def list_unstarted_asks(events: list[logshapes.Event]) -> list[str]:
    """List a task's steps in order while none of them is started, or nothing once one is.

    The asks of a typed thread (its log's events), each still to do: none started, with a commit, ticked or
    closed. Then a commit would name no ask (read_commit_fields), so the hook before it holds it until one is
    started (before_tool._step_first). [] for an old thread, one with no asks, and a thread of only files git
    ignores, whose asks are done by their checks with no commit.
    """
    record = threadrecord.fold_events(events)
    asks = record["asks"]
    if not record["typed"] or record["ignored"] or any(a["state"] != "todo" or a["started"] for a in asks):
        return []
    return [a["id"] for a in asks]


def _files(raw: str) -> tuple[list[str], bool]:
    """List the files a commit changed, and whether one of them is a submodule.

    Each file is its path from the repo's top, and a submodule is mode 160000. Read from `git diff-tree --raw
    -z`: `:<mode> <mode> <sha> <sha> <status>` and its path, two for a rename or copy (the new one kept).
    """
    parts, names, gitlink, i = raw.split("\0"), [], False, 0
    while i < len(parts):
        head = parts[i].split()
        if not parts[i].startswith(":") or len(head) < 5:
            i += 1
            continue
        took = 2 if head[4][:1] in "RC" else 1
        names += parts[i + took : i + took + 1]
        gitlink = gitlink or "160000" in (head[0][1:], head[1])
        i += 1 + took
    return names, gitlink


def _held(events: list[logshapes.Event]) -> dict[str, bool]:
    """Map each commit in a task's log to whether it's still the task's.

    By its sha, for each commit the log has a line for. It's the thread's now when its last line isn't `taken`.
    """
    return {e["sha"]: not e.get("taken") for e in events if e["kind"] == "commit" and e.get("sha")}


def _stamps(data: bytes, word: str) -> list[dict[str, object]]:
    """List the commit stamps whose line holds a given word, in the file's order.

    data is commit-marks.jsonl's bytes, and a line holds word as a JSON string. Only those lines are parsed: the
    file is searched as bytes, so its cost is its size, not its lines (thousands of lines, and growing).
    """
    needle, out, at = json.dumps(word).encode(), [], 0
    while (hit := data.find(needle, at)) >= 0:
        start, end = data.rfind(b"\n", 0, hit) + 1, data.find(b"\n", hit)
        end = len(data) if end < 0 else end
        try:
            d = json.loads(data[start:end])
        except ValueError:  # a line cut short as it was written: not a stamp
            d = None
        out += [d] if isinstance(d, dict) else []
        at = end + 1
    return out


def _missed(home: str, tid: str, held: dict[str, bool], but: Collection[str]) -> list[Mapping[str, object]]:
    """List the stamps of a task's commits that its log has no line for.

    They're the stamps in force (the last line of commit-marks.jsonl for a commit) that name thread tid, for the
    commits held doesn't have and but doesn't name. A typed thread's ID is one threadid.mint_id made, as its
    stamps write it.
    """
    import rewrites  # lazy: start-up

    try:
        with own.open_bytes(os.path.join(home, rewrites.MARKS)) as fh:
            data = fh.read()
    except OSError:  # no commit stamped yet
        return []
    shas = {m.get("sha") for m in _stamps(data, tid)}
    last = lambda sha: [m for m in _stamps(data, sha) if m.get("sha") == sha][-1]
    return _in_force(tid, shas, last, held, but)


def _in_force(
    tid: str,
    shas: Collection[object],
    last: Callable[[str], Mapping[str, object]],
    held: dict[str, bool],
    but: Collection[str],
) -> list[Mapping[str, object]]:
    """Pick the commits still stamped for a task that its log lacks, each as its newest stamp.

    Of the commits shas, those held doesn't have and but doesn't name whose stamp in force (last) still files
    them under thread tid, in sha order.
    """
    out: list[Mapping[str, object]] = []
    resolve = threadid.load_resolver()
    for sha in sorted(s for s in shas if isinstance(s, str) and s and not held.get(s) and s not in but):
        m = last(sha)
        mid = m.get("id")
        if isinstance(mid, str) and mid and resolve(mid) == tid and not m.get("unfiled"):
            out.append(m)
    return out


# commit-marks.jsonl as the move last read it, by the file's identity (_index)
_INDEX: list[tuple[tuple[str, int, int], dict[str, set[str]], dict[str, Mapping[str, object]]]] = []


def _index(home: str) -> tuple[dict[str, set[str]], dict[str, Mapping[str, object]]]:
    """Index the file of commit stamps by the words its lines hold, for a run over every task.

    commit-marks.jsonl is read once for list_missed_commit_lines: {each string a line holds, its keys and values
    at any depth: the commits of the lines holding it} (what _stamps finds by bytes), and {each commit: its last
    line}. Read again when the file changes. Raises OSError when there is no file.
    """
    import rewrites  # lazy: start-up

    p = os.path.join(home, rewrites.MARKS)
    st = own.read_stat(p)
    at = (p, st.st_mtime_ns, st.st_size)
    if _INDEX and _INDEX[0][0] == at:
        return _INDEX[0][1], _INDEX[0][2]
    words: dict[str, set[str]] = {}
    last: dict[str, Mapping[str, object]] = {}
    with own.open_text(p, errors="ignore") as fh:
        for m in base.json_records(fh):
            sha = m.get("sha")
            if not isinstance(sha, str):
                continue  # names no commit: _missed's search finds it and passes it over the same way
            for w in _strings(m):
                words.setdefault(w, set()).add(sha)
            last[sha] = m
    _INDEX[:] = [(at, words, last)]
    return words, last


def _strings(x: object) -> list[str]:
    """Every string in a JSON value, its keys included, at any depth."""
    if isinstance(x, str):
        return [x]
    if isinstance(x, dict):
        return [s for k, v in x.items() for s in [k, *_strings(v)]]
    if isinstance(x, list):
        return [s for v in x for s in _strings(v)]
    return []


def _line(m: Mapping[str, object]) -> logshapes.Event:
    """A commit's line from its stamp, by Shabash, which saw the stamp and not who made the commit."""
    line: logshapes.Event = {"by": logshapes.SHABASH, "kind": "commit", "sha": base.ensure_text(m.get("sha"))}
    for k in ("subject", "sid", "branch", "repo", "copy_of"):
        line[k] = base.maybe_text(m.get(k))
    ask, touches, outside, brought = (m.get(k) for k in FIELDS)
    if isinstance(ask, str):
        line["ask"] = ask
    if isinstance(touches, list):
        line["touches"] = [t for t in touches if isinstance(t, str)]
    if isinstance(outside, bool):
        line["outside"] = outside
    if isinstance(brought, bool):
        line["brought"] = brought
    import rewrites  # lazy: start-up

    line.update(rewrites.lines_of(m))
    return line


def list_missed_commit_lines(home: str, tid: str, events: list[logshapes.Event]) -> list[logshapes.Event]:
    """List the commit lines an old task's log lacks, made from the stamps of its commits.

    One for each commit stamped for thread tid that has no line in its log (events), as _missed finds them, from
    the file read once for the whole move (_index). Each is as its stamp says it, with the stamp's own time: what
    an old thread moved into the record takes (oldthreads). A commit's ask is never one of them: a stamp made
    before the record names none.
    """
    try:
        words, last = _index(home)
    except OSError:  # no commit stamped yet
        return []
    out = []
    for m in _in_force(tid, words.get(tid, set()), last.__getitem__, _held(events), ()):
        line = _line(m)
        line.pop("ask", None), line.pop("touches", None), line.pop("outside", None)
        line["at"] = base.ensure_text(m.get("at"))
        out.append(line)
    return out


def made_good(home: str, tid: str, but: Collection[str] = ()) -> int:
    """Write the commit lines a task's log missed, from their stamps, and return how many it wrote.

    For the typed thread tid, each commit stamped for it (_missed) that its log doesn't hold is written from the
    stamp (_line). but: the commits the caller is about to write itself. Called by each writer of a typed
    thread's log before its own line. Each line is checked against the log and written in one hold of the log's
    lock (threadlog.append_made), so two hooks at once never write one commit twice. Cost: one read of the log,
    and one of commit-marks.jsonl as bytes, of which only the thread's own lines are parsed. Never raises: a line
    that still can't be written, or a log that can't be read, is said in errors.log and tried at the next write.
    """
    try:
        events = threadlog.read_events(home, tid)
        missed = _missed(home, tid, _held(events), but) if logshapes.is_typed(events) else []

        def make(log: int) -> logshapes.Event | None:
            held = _held(threadlog.read_open_events(log))  # the log as it is while it's this writer's alone
            return next((_line(m) for m in missed if not held.get(base.ensure_text(m.get("sha")))), None)

        return sum(threadlog.append_made(home, tid, make) is not None for _ in missed)
    except (OSError, ValueError):
        base.log_failure(f"commit_asks.made_good {tid}")
        return 0
