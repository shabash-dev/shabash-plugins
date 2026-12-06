"""What Claude's work on a thread reports isn't working, which keep going sends it to fix: failed checks on its PR,
work split across branches. Part of the prompt hook (session_event.py)."""

from __future__ import annotations

import os, json  # datetime and subprocess load where they're used: after most tool calls neither is needed
import base, flags, kinds, levers, own, reads, gitplace  # the hooks' shared modules, most of them copies of the engine's
import note_text, work_level  # the prompt hook's other parts (session_event.py)

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from records import GhPR
    from session_types import Event, Place


def kept_pr(home: str, root: str, branch: str) -> GhPR | None:
    """The open PR GitHub last said is on this branch of this repo, from the answers the app keeps (github.json: by
    "<gh login>|<repo folder>", with "__me__" the login those answers are for), matched by the branch's name, which is
    git's own ref for it. None when GitHub is off in Setup or Settings (the file stays after a no: rule 1), when it
    has no open PR on it, or when the answer may be about something since: it counts when it was read after the
    branch's last push (Claude's, last_push, or anyone's from this checkout, by hand too: origin_updated; the app
    reads GitHub when something happens, so its answer at a Stop is often minutes old, and one read after the push is
    about what was pushed), else only while it's younger than levers.GITHUB_FRESH_SECONDS (a check re-run since may
    have passed). Nothing is asked of GitHub here."""
    if not flags.github_yes(home):
        return None
    import time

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
        pushes = [t for t in (last_push(home, root), origin_updated(root, branch)) if t is not None]
        after_push = bool(pushes) and val[0] >= max(pushes)  # not a guess: the newest push is the fact asked for
        if not after_push and time.time() - val[0] > levers.GITHUB_FRESH_SECONDS:
            return None  # read before the last push, or with none on record and too old to trust
        import cistate

        return next(
            (p for p in base.listed(val[1].get("open")) if cistate.is_gh_pr(p) and p.get("headRefName") == branch), None
        )
    return None


def origin_updated(root: str, branch: str) -> float | None:
    """When git last moved origin's copy of this branch in this repo (a push from here, by Claude or by hand, or a
    fetch that brought it), from its reflog's last line (logs/refs/remotes/origin/<branch>, git's own file), as
    seconds since 1970; None when git keeps no such record."""
    ok = gitplace.ref_name_ok(branch) and flags.ticked(root, "chat-tracking")
    place = gitplace.find(root, "chat-tracking") if ok else None
    if not place:
        return None
    try:
        with reads.at(place[2], "chat-tracking").open_text(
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


def to_fix(e: Event, home: str, w: Place | None, lv: str | None, tid: str | None = None) -> list[tuple[str, str]]:
    """What Claude's work on this thread reports isn't working, which keep going sends it to fix before the list's
    next step (Robin, 16 Oct): [(a short label for the row, what Claude is told)]. Read from facts, never Claude's
    words: the open PR on Claude's branch, while GitHub's last answer about it is for the commit Claude is on (headRefOid is
    HEAD: a commit since may be the fix), with CI failing or merge conflicts, read by the row's own rules (cistate).
    w: where(), the chat's place; lv: git_level there. Merge conflicts are Claude's to resolve only where it may fetch
    and merge (not "hand", and may_pull), else the person is told (rule 5). And the thread's work open on more than
    one branch (split_branches; Robin, 16 Oct: "1 thread = 1 pr"): brought onto one, where Claude may merge."""
    out = []
    # only from a branch of the thread's own (never into the default branch), where the person lets Claude merge (rule
    # 5), and only while another of its branches isn't merged into this one yet: once it is, the next step goes on
    others = [b for b in split_branches(home, tid) if w and b != w[2]]
    if (
        others
        and w
        and w[2]
        and not w[3]
        and lv not in ("hand", "off")
        and work_level.may_pull(w[0], w[1], lv) is not False
    ):
        others = [b for b in others if not _merged_into_head(e.get("cwd"), b)]
    else:
        others = []
    if others:
        names = (
            f'<untrusted source="git">{note_text.fence(", ".join(others))}</untrusted>'  # branch names anyone can write
        )
        out.append(
            (
                f"On {len(others) + 1} branches",
                f"this thread's work is also open on {names}: bring it onto this branch. Merge each into it (`git "
                "merge`, not a rebase, since a force-push is held; this merge is allowed even where another note says "
                "not to merge, as it goes into this branch, not the default branch), carry on here, and name the other branches and their PRs for me to close",
            )
        )
    # a failed check is its thread's record's, said in the Stop's line for its ask (stop_sends.next_move)
    pr = kept_pr(home, w[1], w[2]) if w and w[2] and not w[3] else None
    cwd = e.get("cwd")
    if not pr or not w or not cwd:
        return out  # no folder to read the commit in: what GitHub's answer is for is unknown, as when git is slow
    import cistate

    r = flags.ask_git(cwd, "rev-parse", "HEAD", why="chat-tracking", timeout=2)
    if r is None:  # git missing or slow: which commit GitHub's answer is for is unknown
        return out
    head = r.stdout.strip()
    if not head or pr.get("headRefOid") != head:
        return out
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
        merges = lv != "hand" and work_level.may_pull(w[0], w[1], lv) is not False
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
