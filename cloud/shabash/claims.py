"""Let an agent claim a commit or PR Shabash missed, or filed under the wrong task, for the ask it did.

The hooks link work to a task as it's made, by ID (commit_stamps). Work they couldn't see (a commit in the background,
by a helper agent, or in a folder only the shell knew) reaches its task only when the agent names it: add_decision with
`ask` and `commit` or `pr`. The agent's word alone links nothing. A commit must be one git has in a ticked repo, and a
PR one this chat opened, one whose branch or description names the task, or one with a commit this chat or the task
made on its branch (one opened by a background job or a script, whose link no hook saw). And neither may be
another task's: one it decided on, made in another chat, or on a branch linked to it. What it's refused for says what
was found and the call that works.

look reads git and GitHub before the log's lock is taken. What a saved claim changes is written with the decision
(thread_calls.Claim)."""

from __future__ import annotations

import datetime, os, time

import base, chat_marks, chat_place, commit_asks, commit_stamps, default_branch, ghrepo, prmarks, threadid, threadlog
import callrefusals, threadrecord
from thread_calls import Claim  # what its save writes with the decision

TYPE_CHECKING = False  # never true when it runs: the helper loads no typing
if TYPE_CHECKING:
    from typing import Mapping
    import records_task
    from chat_place import ChatPlace

NO_GIT = "no repo Shabash tracks has that commit. Give the whole ID git shows for it, or its PR's link as `pr`"
SEVERAL = "several commits start with that ID. Give the whole ID"
MERGE = "it's a merge. Give the commit it merged, or its PR's link as `pr`"
TAKEN = (
    "{who} has it: {why}. Name a commit or PR made for this task, or call save_task with that task to record it there"
)
NO_READ = "git didn't give its message and files. Call it again"
NO_LINK = "give its link as `pr` (https://github.com/owner/repo/pull/{n})"
NO_ANSWER = "GitHub didn't say which task its branch or description names. Give its commit's ID as `commit` instead"
NO_NAME = (
    "this chat didn't open it, neither its branch nor its description names this task, and no commit on its branch is "
    "this chat's or this task's. Give its commit's ID as `commit` instead"
)


def look(home: str, sid: str, tid: str, agent: str, args: Mapping[str, object]) -> Claim:
    """Find the commit or PR a decision names for its ask, when the thread's record doesn't have it."""
    out = Claim(args)
    now = threadrecord.fold_events(threadlog.read_events(home, tid))
    if args.get("ask") not in now["ids"]["R"] or args.get("result"):
        return out  # refused for that
    commit, pr = args.get("commit"), args.get("pr")
    if isinstance(commit, str) and pr in (None, ""):
        _commit(out, home, sid, tid, agent, now, commit.strip())
    elif commit in (None, ""):
        _pr(out, home, sid, tid, agent, now, pr)
    return out


def _now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def _who(home: str, tid: str) -> str:
    """Name a task as a refusal does: its name and ID."""
    title = threadrecord.fold_events(threadlog.read_events(home, tid))["title"]
    return f"`{title}` ({tid})" if title else f"task {tid}"


def _links(w: chat_place.ChatPlace | None, branch: object, tid: str) -> bool:
    """Whether a branch is the one a thread's list is linked to."""
    got = commit_stamps.linked_thread(w, branch) if isinstance(branch, str) else None
    return bool(got and got[1] == tid)


def _held(home: str, sid: str, was: str, stamp: Mapping[str, object], w: chat_place.ChatPlace | None) -> str | None:
    """Say how a thread is sure to have what was stamped for it, or None when the stamp may be wrong."""
    names = ghrepo.names_now(home)
    kind, got = ("commit", stamp.get("sha")) if "sha" in stamp else ("pr", stamp.get("url"))
    for d in threadrecord.fold_events(threadlog.read_events(home, was))["decisions"]:
        same = d.get("commit") == got if kind == "commit" else threadlog.same_pr(d.get("url"), got, names)
        if same or (kind == "pr" and not d.get("url") and d.get("pr") == stamp.get("number")):
            return f"its {d['id']} names it"
    if stamp.get("sid") != sid:
        return "another chat made it"
    return "its branch is that task's" if _links(w, stamp.get("branch"), was) else None


def _commit(out: Claim, home: str, sid: str, tid: str, agent: str, now: records_task.Record, said: str) -> None:
    """Look up a commit by its ID in each ticked repo, and who has it."""
    if any(c["sha"] == said for c in now["commits"]):
        return  # the thread's already
    found: dict[str, str] = {}  # each commit the ID may mean, with a folder that has it
    if len(said) >= 7 and all(ch in "0123456789abcdef" for ch in said):  # git's own shortest, so never a branch's name
        for folder in chat_place.OnGitHub(home, time.monotonic()).ticked():
            sha = commit_asks.read_git(folder, "rev-parse", "--verify", "--quiet", f"{said}^{{commit}}")
            if sha and sha.strip():
                found.setdefault(sha.strip(), folder)
    if len(found) != 1:
        out.why = SEVERAL if found else NO_GIT
        return
    ((sha, folder),) = found.items()
    if any(c["sha"] == sha for c in now["commits"]):
        out.args = {**out.args, "commit": sha}
        return
    asks, changed = commit_asks.read_commit_fields(home, tid, sid, folder, sha, False)
    if asks.get("brought"):
        out.why = MERGE
        return
    w = chat_place.where(folder, home)
    stamps = [m for m in commit_stamps.stamps_of(home, [sha])[sha] if not m.get("unfiled")]
    last = stamps[-1] if stamps else {}
    was = chat_marks.thread_of(last.get("id"))
    held = _held(home, sid, was, last, w) if was and was != tid else None
    if was and held:
        out.why = TAKEN.format(who=_who(home, was), why=held)
        return
    whole, _, _, subject = commit_stamps.read_commit(lambda *args: commit_asks.read_git(folder, *args), sha)
    if not whole or changed is None:
        out.why = NO_READ
        return
    asks["ask"] = base.ensure_text(out.args.get("ask"))
    branch, repo = base.maybe_text(last.get("branch")), w.project["key"] if w else None
    out.args, out.changed = {**out.args, "commit": sha}, changed
    out.line = commit_stamps.commit_line(agent, sid, (sha, subject, branch, repo), {}, asks, None)
    out.file = os.path.join(home, "commit-marks.jsonl")
    mark = {"sha": sha, "subject": subject, "sid": sid, "task": now["title"] or "", "id": tid, "at": _now()}
    kept = {k: v for k, v in (("branch", branch), ("repo", repo)) if v}
    out.stamps = [{**mark, "cwd": folder, **kept, "claimed": True, **asks}]
    if was and was != tid:
        out.was = was
        out.gone = {"by": threadlog.name_agent(agent), "kind": "commit", "sha": sha, "taken": True, "sid": sid}


def _pr(out: Claim, home: str, sid: str, tid: str, agent: str, now: records_task.Record, said: object) -> None:
    """Look up a PR by its address, or by its number in the chat's own repo, and who has it."""
    github = chat_place.OnGitHub(home, time.monotonic())
    at = callrefusals.pr_address(said)
    if at is None:
        if type(said) is not int or said in now["prs"]:
            return  # the thread's already, or no PR
        w = chat_place.where(chat_place.kept_folder(home, sid), home)
        repo = github.address(w.folder) if w else None
        at = callrefusals.pr_address(f"https://github.com/{repo}/pull/{said}") if repo else None
        if at is None:
            out.why = NO_LINK.format(n=said)
            return
    n, url = at
    if n in now["prs"]:
        return  # the thread's already, or refused as another of its number
    address = prmarks.ADDRESS.match(url)
    names = ghrepo.names_now(home)
    stamps = [
        m for m in prmarks.read_lines(home) if not m.get("unfiled") and threadlog.same_pr(m.get("url"), url, names)
    ]
    made = prmarks.list_prs_made(None, address.group(1), home) if address else []
    was = next((m.thread for m in reversed(made) if m.number == n and m.thread), None)
    opened = next((m for m in reversed(stamps) if m.get("how") == "opened" and m.get("sid") == sid), None)
    last: dict[str, object] = (
        next((m for m in reversed(stamps) if chat_marks.thread_of(m.get("id")) == was), {}) if was else {}
    )
    mark: dict[str, object] = {**(opened or {"number": n, "url": url})}
    if not opened or was not in (None, tid):
        out.why = _pr_why(home, sid, tid, url, address.group(1) if address else "", was, last, opened, github, mark)
        if out.why:
            return
    mark = {k: v for k, v in mark.items() if k not in ("no_thread", "at", "task", "id")}
    mark.update({"id": tid, "task": now["title"] or "", "at": _now()})
    out.args = {**out.args, "pr": url}
    by = threadlog.name_agent(agent)
    out.line = {"by": by, "kind": "pr", "number": n, "url": url}
    for k in ("at", "how", "sid", "branch", "repo"):
        if isinstance(v := mark.get(k), str) and v:
            out.line[k] = v
    out.file, out.stamps = prmarks.find_marks_file(home), [mark]
    if was and was != tid:
        # the earlier stamp is taken back by the PR's address; "": one with no address is never taken back for its number
        out.stamps.insert(0, {"number": n, "url": url, "repo": last.get("repo") or "", "unfiled": True, "at": _now()})
        out.was, out.gone = was, {"by": by, "kind": "pr", "number": n, "url": url, "taken": True, "sid": sid}


def _branch_says(home: str, sid: str, tid: str, w: ChatPlace | None, branch: str) -> tuple[str | None, bool]:
    """Say whose commits a PR's branch has: another task's, and whether any is this chat's or task's.

    Read from the stamps Shabash saved as each commit was made (its newest one), by the branch and repo they name. The
    repo's default branch says nothing, since every task's work lands there, nor does a commit carried from elsewhere."""
    if not w or branch == default_branch.default_of(w.project):
        return None, False
    newest = {
        m.get("sha"): m
        for m in chat_marks.jsonl(os.path.join(home, "commit-marks.jsonl"))
        if m.get("branch") == branch and m.get("repo") == w.project["key"] and not m.get("carried")
    }
    kept = [m for m in newest.values() if not m.get("unfiled")]
    other = next((t for m in kept if (t := chat_marks.thread_of(m.get("id"))) and t != tid), None)
    return other, any(m.get("sid") == sid or chat_marks.thread_of(m.get("id")) == tid for m in kept)


def _pr_why(
    home: str,
    sid: str,
    tid: str,
    url: str,
    repo: str,
    was: str | None,
    last: Mapping[str, object],
    opened: Mapping[str, object] | None,
    github: chat_place.OnGitHub,
    mark: dict[str, object],
) -> str | None:
    """Say why a PR can't be this thread's, or None when it can.

    It's one this chat didn't open, or one stamped for another thread.
    GitHub's own answer settles it: the thread its description or its branch names (added to mark, with the branch). One
    that names none is this thread's only when this chat opened it and the other has it by an automatic stamp alone, or
    when the commits made on its branch say so (_branch_says)."""
    import mergegate

    w = commit_stamps.repo_place(home, repo, github)
    held = _held(home, sid, was, last, w) if was and was != tid else None
    if was and held:
        return TAKEN.format(who=_who(home, was), why=held)
    folder = w.folder if w else chat_place.kept_folder(home, sid) or home
    got = commit_stamps.pr_head(url, folder, time.monotonic() + mergegate.GH_SECONDS)
    if got is None:
        return NO_ANSWER
    branch, carried = got
    by_branch = commit_stamps.branch_thread(home, w, branch)
    names = threadid.resolve_any_id(carried) if carried else by_branch[1] if by_branch else None
    if names and names != tid:
        return TAKEN.format(who=_who(home, names), why=f"its {'description' if carried else 'branch'} names that task")
    how = "line" if carried else "branch"
    if not names and not opened:
        other, made_here = _branch_says(home, sid, tid, w, branch)
        if other:
            return TAKEN.format(who=_who(home, other), why="a commit on its branch is that task's")
        if not made_here:
            return NO_NAME
        how = "commits"
    mark.update({"branch": branch, **({} if opened else {"how": how})})
    if w:
        mark["repo"] = w.project["key"]
    else:
        mark.pop("repo", None)
    return None
