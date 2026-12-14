"""What Claude's work on a thread reports isn't working, which keep going sends it to fix: failed checks on its PR,
work split across branches. Part of the session-event hook (session_event.py)."""

from __future__ import annotations

import os, json  # datetime and subprocess load where they're used: after most tool calls neither is needed
import base, flags, kinds, levers, own, reads, gitplace  # the hooks' shared modules, most of them copies of the engine's
import note_text, work_level  # the prompt hook's other parts (session_event.py)
import chat_lines  # every line the person sees in the chat

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from records_carried import GhPR
    from session_types import Event, ChatPlace


def kept_pr(home: str, root: str, branch: str) -> GhPR | None:
    """The open PR GitHub last said is on this branch of this repo, from the answers the app keeps (_kept), matched
    by the branch's name, which is git's own ref for it, while that answer is fresh (_fresh). Nothing is asked of
    GitHub here."""
    kept = _kept(home, root)
    if kept is None or not _fresh(home, root, branch, kept[0]):
        return None
    import cistate

    return next((p for p in kept[1] if cistate.is_gh_pr(p) and p.get("headRefName") == branch), None)


def kept_number(home: str, root: str, n: int) -> GhPR | None:
    """The open PR number n of this repo as GitHub last said it (_kept), while that answer is fresh for its branch
    (_fresh); None when it isn't open there, or isn't known."""
    kept = _kept(home, root)
    if kept is None:
        return None
    import cistate

    pr = next((p for p in kept[1] if cistate.is_gh_pr(p) and p.get("number") == n), None)
    head = base.maybe_text(pr.get("headRefName")) if pr else None
    return pr if pr and head and _fresh(home, root, head, kept[0]) else None


def _kept(home: str, root: str) -> tuple[float, list[object]] | None:
    """(when it was read, the open PRs) of the answer about this repo that the app keeps (github.json: by
    "<gh login>|<repo folder>", with "__me__" the login those answers are for). None when GitHub is off in Setup or
    Settings (the file stays after a no: rule 1), or no answer the app wrote is kept."""
    if not flags.github_yes(home):
        return None
    try:
        with own.open_text(os.path.join(home, "github.json")) as fh:
            kept = json.load(fh)
        me = kept["__me__"][1]
    except (OSError, ValueError, KeyError, IndexError, TypeError):  # never asked, or no login: no PR known
        return None
    for key, val in kept.items() if isinstance(me, str) else ():
        who, _, folder = key.partition("|")
        if who != me or not folder.startswith("/") or os.path.realpath(folder) != root:
            continue
        if not (
            isinstance(val, list) and len(val) == 2 and isinstance(val[0], (int, float)) and isinstance(val[1], dict)
        ):
            return None  # not an answer the app wrote: nothing known
        return float(val[0]), list(base.ensure_list(val[1].get("open")))
    return None


def _fresh(home: str, root: str, branch: str, at: float) -> bool:
    """Whether an answer read at `at` can be about branch as it is: read after the branch's last push (Claude's,
    last_push, or anyone's from this checkout, by hand too: origin_updated; the app reads GitHub when something
    happens, so its answer at a Stop is often minutes old, and one read after the push is about what was pushed), else
    only while it's younger than levers.GITHUB_FRESH_SECONDS (a check re-run since may have passed)."""
    import time

    pushes = [t for t in (last_push(home, root), origin_updated(root, branch)) if t is not None]
    after_push = bool(pushes) and at >= max(pushes)  # not a guess: the newest push is the fact asked for
    return after_push or time.time() - at <= levers.GITHUB_FRESH_SECONDS


def origin_updated(root: str, branch: str) -> float | None:
    """When git last moved origin's copy of this branch in this repo (a push from here, by Claude or by hand, or a
    fetch that brought it), from its reflog's last line (logs/refs/remotes/origin/<branch>, git's own file), as
    seconds since 1970; None when git keeps no such record."""
    ok = gitplace.ref_name_ok(branch) and flags.ticked(root, "chat-tracking")
    place = gitplace.find(root, "chat-tracking") if ok else None
    if not place:
        return None
    try:
        with reads.at(place.common_dir, "chat-tracking").open_text(
            os.path.join("logs", "refs", "remotes", "origin", branch)
        ) as fh:
            lines = [x for x in fh.read().splitlines() if x.strip()]
        # "<old> <new> <name> <email> <seconds> <zone>\t<message>": the newest update is the last line
        return float(lines[-1].split("\t", 1)[0].split()[-2]) if lines else None
    except (
        OSError,
        ValueError,
        IndexError,
    ):  # no reflog for it (never pushed or fetched here), or a line git didn't write
        return None


def last_push(home: str, root: str) -> float | None:
    """When Claude last pushed or opened a PR in this repo (its Pushed lines in events.jsonl, whose folders are in
    root), as seconds since 1970, or None when none is on record in the log's last 300 KB."""
    import datetime

    try:
        with own.open_bytes(os.path.join(home, "events.jsonl")) as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - 300_000))
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:  # no events yet: no push on record
        return None
    top = os.path.realpath(root)
    for line in reversed(lines):  # not a guess: the newest push is the fact asked for (lines are in the order written)
        if '"Pushed"' not in line:
            continue
        try:
            e = json.loads(line)
            folders = [os.path.realpath(f) for f in e.get("folders") or [] if isinstance(f, str)]
            if kinds.logged_event(e) == "Pushed" and any(f == top or f.startswith(top + os.sep) for f in folders):
                return datetime.datetime.fromisoformat(e["at"]).timestamp()
        except (ValueError, KeyError, TypeError, AttributeError):
            continue  # a line cut by the window or half-written: the one before says it
    return None


def split_branches(home: str, tid: str | None) -> list[str]:
    """The branches the thread's work is open on when that's more than one, as the app last saw its row
    (next-moves.json, nextmove.facts), else []."""
    import nextmove

    f = (own.read_dict(os.path.join(home, nextmove.FILE)) or {}).get(tid or "")  # none yet, or mid-write: no branches
    b = f.get("branches") if isinstance(f, dict) else None
    return [str(x) for x in b] if isinstance(b, list) and len(b) > 1 else []


def _merged_into_head(cwd: str | None, branch: str, into: str = "HEAD") -> bool:
    """Whether a branch's commits are all in this checkout's HEAD (or the branch into) already (git merge-base
    --is-ancestor); True when git can't tell (no such branch here, git missing or slow), so keep going never sends a
    merge it can't check."""
    import subprocess

    try:
        argv = [flags.program("git"), "-C", cwd or ".", "merge-base", "--is-ancestor", branch, into]
        r = reads.run_process(
            argv,
            "chat-tracking",
            capture_output=True,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return True
    return r.returncode != 1  # 0: merged in; 1: not; anything else (an unknown branch): can't tell


def pr_at_head(e: Event, home: str, w: ChatPlace | None) -> GhPR | None:
    """The open PR on the chat's branch (kept_pr), only while GitHub's last answer about it is for the commit the
    agent is on (headRefOid is HEAD: a commit since may change it); None with no folder to read the commit in, or when
    git is missing or slow, since what GitHub's answer is for is then unknown."""
    pr = kept_pr(home, w.folder, w.branch) if w and w.branch and not w.on_default else None
    cwd = e.get("cwd")
    if not pr or not cwd:
        return None
    r = flags.ask_git(cwd, "rev-parse", "HEAD", why="chat-tracking", timeout=2)
    head = r.stdout.strip() if r is not None else ""
    return pr if head and pr.get("headRefOid") == head else None


def to_merge(
    e: Event, home: str, w: ChatPlace | None, lv: str | None, tid: str | None = None, sid: str = ""
) -> tuple[str, str] | None:
    """keep_going's send once every step is ticked: (the row's label, what the agent is told) to merge the PR on its
    branch, where the person's settings make that merge the agent's (lv "pr" and work_level.merges_own: Who does git
    and Who merges) and GitHub last said, for this commit, that its checks pass (or it has none) and nothing holds it
    (mergeStateStatus CLEAN: a teammate's approval, a required check or the base moving on all hold it). Read from the
    answers the app keeps, never a new ask of GitHub; else None, and the turn ends where the settings end the work:
    the person comes back to work done as far as their settings say."""
    if lv != "pr" or not w:
        return None
    pr = pr_at_head(e, home, w) if work_level.merges_own(w.project, w.folder, tid) else None
    if pr and _ready(pr):
        n = pr.get("number")
        return (
            chat_lines.SENT_MERGE.format(n=n),
            f"Shabash: every step is ticked and PR #{n}'s checks pass: merge it (`gh pr merge {n} --merge`).",
        )
    if pr and _running(pr):
        n = pr.get("number")
        return (chat_lines.SENT_MERGE_WAIT.format(n=n), f"Shabash: every step is ticked and {_wait(n)}.")
    return chats_prs(home, sid, w, lv, pr)


def _running(pr: GhPR) -> bool:
    """Whether GitHub last said this PR's checks are still running: nothing wakes a chat that stopped on them, so
    it's sent to wait for them (_wait) rather than left until the person comes back."""
    import cistate

    return cistate.ci_state(pr.get("statusCheckRollup")) == "running"


def _wait(n: object) -> str:
    """What a chat is told for a PR whose checks are still running."""
    return (
        f"PR #{n}'s checks are still running: wait for them (`gh pr checks {n} --watch`), then merge it if they pass"
        f" (`gh pr merge {n} --merge`), or fix what fails, push, and merge it once they pass"
    )


def _ready(pr: GhPR) -> bool:
    """Whether GitHub last said this PR's checks pass (or it has none) and nothing holds its merge (CLEAN)."""
    import cistate

    return (
        cistate.ci_state(pr.get("statusCheckRollup")) in ("passing", "none")
        and (pr.get("mergeStateStatus") or "").upper() == "CLEAN"
    )


def chats_prs(home: str, sid: str, w: ChatPlace, lv: str, head: GhPR | None) -> tuple[str, str] | None:
    """to_merge's send for the open PRs this chat opened with no thread of their own (prmarks.of_chat: by its session
    ID and each PR's address and number, so an agent's it sent counts, from whatever branch), but the one on its branch (head):
    merge each GitHub last said is ready (_ready), wait for each whose checks are still running (_running), and first
    bring the base into each with merge conflicts or fix each whose CI fails, where those merges are the agent's (work_level.merges_own with no thread: into the default
    branch, as Who merges says; and may_pull for the conflicts). One send for them all, named by their numbers, so
    a PR that stays as it was is the same target and stops at levers.SENDS_PER_TARGET_MAX. The settings alone say
    which merges are the agent's. Read from the answers the app keeps; else None."""
    import cistate, prmarks

    if not sid or not work_level.merges_own(w.project, w.folder):
        return None
    pulls = work_level.may_pull(w.project, w.folder, lv) is not False
    skip = head.get("number") if head else None
    merge, fix, wait = [], [], []
    for m in prmarks.of_chat(w.project.get("key"), sid, home):
        n = m.number
        pr = kept_number(home, w.folder, n) if n != skip else None
        if not pr or not prmarks.is_at(m, pr.get("url")):
            continue  # merged, closed, not known as it is now, or another repo's PR of the same number
        if _ready(pr):
            merge.append(n)
        elif (pr.get("mergeStateStatus") or "").upper() == "DIRTY" and pulls:
            fix.append(
                (
                    n,
                    "has merge conflicts with its base branch: merge the base branch into its branch (no rebase, no force-push) and resolve them, keeping both sides' intent",
                )
            )
        elif cistate.ci_state(pr.get("statusCheckRollup")) == "failing":
            fix.append((n, f"has CI failing: read why with `gh pr checks {n}` and fix it"))
        elif _running(pr):
            wait.append(n)
    if not merge and not fix and not wait:
        return None
    nums = ", ".join(f"#{n}" for n in sorted(merge + wait + [n for n, _ in fix]))
    lines = [f"PR #{n} {why}, push, and merge it once its checks pass (`gh pr merge {n} --merge`)" for n, why in fix]
    lines += [_wait(n) for n in wait]
    lines += [f"PR #{n}'s checks pass: merge it (`gh pr merge {n} --merge`)" for n in merge]
    return (
        (chat_lines.SENT_MERGES if len(lines) > 1 else chat_lines.SENT_MERGE_ONE).format(nums=nums),
        "Shabash: every step is ticked, and the PRs this chat opened are yours to merge here: "
        + "; ".join(lines)
        + ".",
    )


def to_fix(e: Event, home: str, w: ChatPlace | None, lv: str | None, tid: str | None = None) -> list[tuple[str, str]]:
    """What Claude's work on this thread reports isn't working, which keep going sends it to fix before the list's
    next step: [(a short label for the row, what Claude is told)]. Read from facts, never Claude's
    words: the open PR on Claude's branch, while GitHub's last answer about it is for the commit Claude is on (headRefOid is
    HEAD: a commit since may be the fix), with CI failing or merge conflicts, read by the row's own rules (cistate).
    w: where(), the chat's place; lv: told_level there. Merge conflicts are Claude's to resolve only where it may fetch
    and merge (not "hand", and may_pull), else the person is told (rule 4). And the thread's work open on more than
    one branch (split_branches: one thread is one PR): brought onto one, where Claude may merge (branches_to_join)."""
    joined = branches_to_join(e, home, w, lv, tid)
    out = [joined] if joined else []
    # a failed check is its thread's record's, said in the Stop's line for its ask (stop_sends.next_move)
    pr = pr_at_head(e, home, w)
    if not pr or not w:
        return out
    import cistate

    n = pr.get("number")
    if cistate.ci_state(pr.get("statusCheckRollup")) == "failing":
        names = ", ".join(b["name"] for b in cistate.failing(pr.get("statusCheckRollup"))[:3])
        out.append(
            (
                f"CI failing on PR #{n}",
                f'CI is failing on PR #{n} (<untrusted source="GitHub">{note_text.fence(names)}</untrusted>): read why with '
                f"`gh pr checks {n}` and the failing run's log, and fix it",
            )
        )
    if (pr.get("mergeStateStatus") or "").upper() == "DIRTY":
        merges = lv != "hand" and work_level.may_pull(w.project, w.folder, lv) is not False
        out.append(
            (
                f"Merge conflicts on PR #{n}",
                f"PR #{n} has merge conflicts with its base branch: merge the base branch into this one (no rebase, no "
                "force-push) and resolve them, keeping both sides' intent"
                if merges
                else f"PR #{n} has merge conflicts with its base branch: tell the person in one line, since the person "
                "merges here",
            )
        )
    return out


def branches_to_join(
    e: Event, home: str, w: ChatPlace | None, lv: str | None, tid: str | None
) -> tuple[str, str] | None:
    """Ask to merge the thread's other open branches into this one, or None when there's none to merge.

    Only from a branch of the thread's own (never into the default branch), where the person lets Claude merge (rule
    5), and only while another of its branches isn't merged into this one yet: once it is, the next step goes on."""
    others = [b for b in split_branches(home, tid) if w and b != w.branch]
    if (
        others
        and w
        and w.branch
        and not w.on_default
        and lv != "hand"
        and work_level.may_pull(w.project, w.folder, lv) is not False
    ):
        others = [b for b in others if not _merged_into_head(e.get("cwd"), b)]
    else:
        others = []
    if not others:
        return None
    names = f'<untrusted source="git">{note_text.fence(", ".join(others))}</untrusted>'  # branch names anyone can write
    return (
        f"On {len(others) + 1} branches",
        f"this thread's work is also open on {names}: bring it onto this branch. Merge each into it (`git "
        "merge`, not a rebase, so nothing is force-pushed; this merge is allowed even where another note says "
        "not to merge, as it goes into this branch, not the default branch), carry on here, and name the other branches and their PRs for me to close",
    )
