"""A merge waits for its checks (Robin, 13 Oct), where the person added the checks-before-merge block for the repo
(blocks.py; Robin, 3 Dec: none until added): `gh pr merge` is refused while the PR's checks
on GitHub failed, were cancelled or haven't finished, and `gh pr ready` while they failed or were cancelled. On 13 Oct Claude ran
`gh pr checks 55 | tail -3; gh pr merge 55 --merge`: the checks printed `lint fail` and the merge went through in the
same command. GitHub's own required checks need GitHub Pro on a private repo, so Shabash holds the merge itself.

Fitted to how teams differ (Robin, 16 Oct: "consider how different teams vary"):
- a repo that sets required checks waits only on those, as GitHub does: a coverage check or preview deploy that's
  allowed to fail doesn't hold the merge. A repo with none (any private repo on GitHub's free plan) waits on all.
- `gh pr ready` doesn't wait on checks still running: many teams' CI only starts once a PR is ready, so it would never
  be marked ready.
- `gh pr merge --auto` goes through on a repo with required checks: GitHub waits for them before it merges, and a merge
  queue only takes a PR whose required checks passed. With none, GitHub could merge at once, so it's held.
- the checks are read from `gh pr checks`' plain output, not `--json`, which gh 2.36 (Robin's, 16 Oct) doesn't have:
  read with `--json`, every merge on an older gh was held as unreadable.

Read from GitHub through the person's own `gh` (trust rule 1: their PRs and CI), at the path Setup saved (rule 2).
A repo with no checks has nothing to wait for, once the PR hasn't changed for levers.CHECKS_START_SECONDS: right
after a push GitHub hasn't listed the checks yet, and #132 merged 9 seconds after it opened (16 Oct). When the checks can't be read (signed out, offline), the merge waits
too, and the refusal says why: a result not seen isn't a pass. A merge Claude makes another way (`gh api`, curl,
GitHub's MCP tool) is refused by mergeroutes.py, so it comes here; one on GitHub's website is the person's own.

A PR is reviewed before it's ready (Robin, 26 Oct), where the person added the review-first block for the repo: `gh pr ready` and `gh pr merge`
are also held while the PR's description has no `## Review` part, the part Shabash's PR reviewer agent returns
(thread_cmd.review_step). That covers a draft PR Done opened outside any chat: it's reviewed before it's marked ready.
The description is read from GitHub at the same time as the checks, so the hook waits for one answer, not two.

before_tool.held calls hold(); a command without `gh pr`
in it costs one string test."""

from __future__ import annotations

import os, re, subprocess, threading
from functools import partial

TYPE_CHECKING = False  # typing is for the type checker only: this runs on every merge Claude makes
if TYPE_CHECKING:
    from typing import Callable, Literal

    from rulebook import Said
    from session_types import Event

    GhFailure = Literal["", "timeout", "start"]  # gh answered; it didn't in the time it had; it couldn't start

import reads  # the gh runs, and why (a copy of the engine's)
import shwords  # a command's words as shlex reads them, in one pass (a copy of the engine's)

# Claude's command split into the commands it runs, wherever one starts: after ;, &&, ||, a pipe or a new line
SEGMENTS = re.compile(r"&&|\|\||[;|\n]")
# GitHub's buckets for a check (the second column of `gh pr checks`): the ones a merge waits on, and `gh pr ready`
WAIT = {"fail": "failed", "cancel": "was cancelled", "pending": "hasn't finished"}
READY_WAIT = ("fail", "cancel")
BUCKETS = {*WAIT, "pass", "skipping"}
# gh's flags for `pr merge` / `pr ready` that take a value, so the PR named after them isn't mistaken for one
VALUED = {
    "-R",
    "--repo",
    "-t",
    "--subject",
    "-b",
    "--body",
    "-F",
    "--body-file",
    "--match-head-commit",
    "-A",
    "--author-email",
}
GH_SECONDS = 4  # Claude Code gives a hook 5 seconds; reading the checks is one call to GitHub, this is its backstop
# the review's part in a PR's description, as the reviewer agent writes it: its own heading line
REVIEWED = re.compile(r"^## Review[ \t]*$", re.M)
NEXT_HEADING = re.compile(r"^#{1,2} ", re.M)  # where the part ends: the next heading of its level or above


def segment_words(command: str) -> list[list[str]]:
    """The words of each command in a shell command (SEGMENTS), with any VAR=value before it taken off."""
    out = []
    for seg in SEGMENTS.split(command):
        try:
            words = shwords.words(seg)
        except ValueError:  # an open quote: the part we can read is still checked
            words = seg.split()
        while words and "=" in words[0] and not words[0].startswith("-"):
            words = words[1:]  # VAR=value before the command
        out.append(words)
    return out


def merges(command: str, cwd: str | None = None) -> list[tuple[str, list[str], str | None, bool]]:
    """[(verb, arguments to name the same PR, the folder it runs in, whether it's --auto)] for each `gh pr merge` or
    `gh pr ready` in a shell command: the PR's number, URL or branch if given, -R/--repo if given, and the folder after
    any `cd` before it in the same command."""
    return [m[:4] for m in pinned(command, cwd)]


def pinned(command: str, cwd: str | None = None) -> list[tuple[str, list[str], str | None, bool, str | None]]:
    """merges(), each with the commit its --match-head-commit names, or None."""
    out = []
    for words in segment_words(command):
        if len(words) == 2 and words[0] == "cd":
            cwd = os.path.join(cwd or "", os.path.expanduser(words[1]))
            continue
        if len(words) < 3 or not words[0].endswith("gh") or words[1] != "pr" or words[2] not in ("merge", "ready"):
            continue
        pick: list[str] = []
        repo: list[str] = []
        auto = False
        head: str | None = None
        i = 3
        while i < len(words):
            w = words[i]
            if w in ("-R", "--repo") and i + 1 < len(words):
                repo = [w, words[i + 1]]
                i += 2
                continue
            if w == "--match-head-commit" and i + 1 < len(words):
                head = words[i + 1]
                i += 2
                continue
            if w.startswith("--repo="):
                repo = [w]
            elif w.startswith("--match-head-commit="):
                head = w.split("=", 1)[1]
            elif w == "--auto":
                auto = True
            elif w in VALUED:
                i += 1  # its value
            elif not w.startswith("-") and not pick:
                pick = [w]
            i += 1
        out.append((words[2], pick + repo, cwd, auto, head))
    return out


ADMIN_REFUSED = (
    "Never merge with `--admin`: it goes past GitHub's own rules for the branch (a required review or check). Run "
    "`gh pr merge` without `--admin`; if GitHub's rules still hold the PR, tell the person what they wait on."
)


def admin_held(command: str) -> Said | None:
    """The refusal of a `gh pr merge --admin` anywhere in a shell command (Robin, 21 Nov: docs/SETTINGS.md Y1), else None;
    before_tool runs it where the person added the checks-before-merge block for the repo (blocks.py). Read without
    GitHub: the flag alone says it. Each command is read as the other holds read one (cmdwords.commands: wrappers such
    as env off, a shell's -c read inside), with gh's -R/--repo before `pr`."""
    import cmdwords

    for words in cmdwords.commands(command):
        inner = cmdwords.shell_c(words)
        if inner is not None:
            said = admin_held(inner)
            if said:
                return said
            continue
        if _admin_merge(cmdwords.plain(words)):
            import rulebook

            return rulebook.held("R-merge-admin", ADMIN_REFUSED)
    return None


ADMIN_OFF = {"false", "f", "0"}  # the values gh (Go's ParseBool) reads as false: `--admin=false` merges as usual


def _admin_merge(words: list[str]) -> bool:
    """Whether these words are `gh pr merge` with --admin on: --admin, or --admin=<a value gh reads as true>."""
    if not words or os.path.basename(words[0]) != "gh":
        return False
    rest, i = words[1:], 0
    while i < len(rest) and rest[i].startswith("-"):  # gh's own options before the command: -R a/b, --repo=a/b
        i += 2 if rest[i] in ("-R", "--repo") else 1
    if " ".join(rest[i : i + 2]) != "pr merge":
        return False
    for w in rest[i + 2 :]:
        name, eq, value = w.partition("=")
        if name == "--admin" and (not eq or value.lower() not in ADMIN_OFF):
            return True
    return False


class GhAnswer:
    """What one run of gh gave: its exit code and output, or the failure that kept it from answering (failed, with the
    system's reason when it couldn't start). Each caller words what it read; why() is the words most of them share."""

    __slots__ = ("code", "out", "err", "failed", "strerror")

    def __init__(
        self, code: int = 0, out: str = "", err: str = "", failed: GhFailure = "", strerror: str | None = None
    ) -> None:
        self.code, self.out, self.err, self.failed, self.strerror = code, out, err, failed, strerror

    def why(self) -> str:
        """Why gh gave no answer, in the words the merge holds say it ("" when it answered)."""
        if self.failed == "timeout":
            return f"GitHub didn't answer within {GH_SECONDS} seconds"
        return f"`gh` couldn't start ({self.strerror})" if self.failed == "start" else ""

    def said(self) -> str:
        """The first line gh printed, its error before its output, "" when it printed nothing."""
        lines = (self.err or self.out).strip().splitlines()
        return lines[0] if lines else ""


def gh_answer(gh: str, argv: list[str], cwd: str | None, seconds: float) -> GhAnswer:
    """gh run once with argv in cwd (none: the hook's folder), recorded as a GitHub read, given seconds to answer."""
    try:
        r = reads.run_process([gh, *argv], "github", cwd=cwd or None, capture_output=True, text=True, timeout=seconds)
    except subprocess.TimeoutExpired:
        return GhAnswer(failed="timeout")
    except OSError as failed:  # gh missing or not runnable
        return GhAnswer(failed="start", strerror=failed.strerror)
    return GhAnswer(r.returncode, r.stdout or "", r.stderr or "")


def rows(text: str) -> list[dict[str, str]]:
    """The checks in `gh pr checks`' piped output, one tab-separated row each: name, bucket, time, link, note."""
    out = []
    for line in text.splitlines():
        cols = line.split("\t")
        if len(cols) > 1 and cols[1] in BUCKETS:
            out.append({"name": cols[0], "bucket": cols[1]})
    return out


def checks(
    gh: str, args: list[str], cwd: str | None, seconds: float = GH_SECONDS
) -> tuple[list[dict[str, str]] | None, bool, str]:
    """The PR's checks as GitHub reports them, whether they're only the ones the repo requires, and why they couldn't
    be read when they couldn't (None). The required ones and all of them are asked for at once; a repo that sets none,
    or a gh too old for --required, gets all of them. seconds: what's left of the hook's time."""
    said = [("", ""), ("", "")]  # (out, err) for --required, then for all checks
    problem: list[str] = []

    def read(i: int, extra: list[str]) -> None:
        a = gh_answer(gh, ["pr", "checks", *args, *extra], cwd, seconds)
        if a.failed:
            problem.append(a.why())
        else:
            said[i] = (a.out, a.err.strip())

    # the required ones and all of them at once, so a repo without required checks costs one wait, not two
    both = [threading.Thread(target=read, args=(i, extra)) for i, extra in enumerate((["--required"], []))]
    for th in both:
        th.start()
    for th in both:
        th.join()
    if problem:
        return None, False, problem[0]
    (out, err), (out_all, err_all) = said
    required = not ("no required checks reported" in err or "unknown flag: --required" in err)
    if not required:
        out, err = out_all, err_all
    if "no checks reported" in err:
        return [], required, ""
    found = rows(out)
    if found:
        return found, required, ""
    why = (err or out).strip()
    return None, required, why.splitlines()[0] if why else "`gh pr checks` printed no checks"


def fresh(gh: str, args: list[str], cwd: str | None, seconds: float = GH_SECONDS) -> str | None:
    """Why a PR with no checks reported may still get some, or None: it changed (a push) less than
    levers.CHECKS_START_SECONDS ago, or when it changed couldn't be read. seconds: what's left of the hook's time."""
    import datetime, json, levers

    a = gh_answer(gh, ["pr", "view", *args, "--json", "updatedAt"], cwd, seconds)
    if a.failed == "timeout":
        return "GitHub didn't answer in time, so it isn't known whether they have started."
    if a.failed:
        return f"none are reported, and `gh` couldn't start ({a.strerror}) to say when it last changed."
    try:  # gh's answer whatever its exit code: an error isn't JSON
        at = datetime.datetime.fromisoformat(json.loads(a.out)["updatedAt"].replace("Z", "+00:00"))
    except (ValueError, KeyError, TypeError):  # not the PR's answer: gh's error instead
        return f"none are reported, and when it last changed couldn't be read ({a.said() or 'no answer'})."
    age = (datetime.datetime.now(datetime.timezone.utc) - at).total_seconds()
    if age < levers.CHECKS_START_SECONDS:
        return (
            f"none are reported yet, and it changed {int(age)} seconds ago: GitHub may not have started them. "
            "Wait a minute."
        )
    return None


def head_of(gh: str, args: list[str], cwd: str | None) -> tuple[str | None, str]:
    """The commit the PR's branch is at on GitHub, else (None, why it couldn't be read)."""
    import json

    a = gh_answer(gh, ["pr", "view", *args, "--json", "headRefOid"], cwd, GH_SECONDS)
    if a.failed:
        return None, a.why()
    try:  # gh's answer whatever its exit code: an error isn't JSON
        head = json.loads(a.out)["headRefOid"]
    except (ValueError, KeyError, TypeError):  # not the PR's answer: gh's error instead
        return None, a.said() or "gh gave no answer"
    return (head, "") if isinstance(head, str) and head else (None, "GitHub named no head commit")


def unpinned(named: str, pin: str | None, head: str) -> str | None:
    """Why a merge whose checks passed on head must name it, else None: `--match-head-commit` makes GitHub merge that
    commit or nothing, so a push after the checks were read can't merge unchecked (Robin, 4 Dec). Checking the head again
    here instead would leave the time between this hook and GitHub's merge open; the pin closes it."""
    if pin and pin.lower() == head.lower():
        return None
    again = f"Run the merge again with `--match-head-commit {head}`"
    if pin:
        return (
            f"`--match-head-commit {pin}` isn't {named}'s head: GitHub has it at {head}, and its checks are for that. "
            f"{again} to merge that commit."
        )
    return f"{named}'s checks passed on {head}. {again}, so GitHub merges that commit and refuses if the branch moves first."


def unreviewed(gh: str, args: list[str], cwd: str | None) -> tuple[bool, str] | None:
    """None when the PR's description has its `## Review` part, else (read, why): read is True when the description was
    read and has none, False when it couldn't be read (a result not seen isn't a pass)."""
    import json

    a = gh_answer(gh, ["pr", "view", *args, "--json", "body"], cwd, GH_SECONDS)
    if a.failed:
        return False, a.why()
    try:  # gh's answer whatever its exit code: an error isn't JSON
        body = json.loads(a.out)["body"]
    except (ValueError, KeyError, TypeError):  # not the PR's answer: gh's error instead
        return False, a.said() or "gh gave no answer"
    return reviewed(body if isinstance(body, str) else "")


def reviewed(body: str) -> tuple[bool, str] | None:
    """None when a PR's description has its `## Review` part with words in it, else why not: a bare heading isn't a
    review (the rule audit, 14 Nov: Claude could pass the hold by writing the heading alone). Any reviewer's words
    count, the person's own reviewer agent's included, so no format is asked for."""
    parts = [NEXT_HEADING.split(body[m.end() :], 1)[0] for m in REVIEWED.finditer(body)]
    if not parts:
        return True, "its description has no `## Review` part"
    # any one with words: an empty one a template left above the reviewer's doesn't hold it (the review of #995)
    return None if any(p.strip() for p in parts) else (True, "its description's `## Review` part is empty")


def review_ask(verb: str, named: str, args: list[str], gap: tuple[bool, str]) -> str:
    """What Claude is told when the review holds the command (gap, from unreviewed): run the reviewer and put its part
    in the description, or, when the description couldn't be read, why."""
    import thread_cmd

    read, why = gap
    if not read:
        return (
            f"`gh pr {verb}` waits until Shabash can see {named} was reviewed, and its description couldn't be read: "
            f"{why}. Run `{' '.join(['gh pr view', *args])}` and fix what it says, then try again."
        )
    return (
        f"`gh pr {verb}` waits for {named}'s review: {why}. To review it, {thread_cmd.review_run()} (`gh pr edit "
        "--body-file`). Then try again."
    )


CHECKS_LINE = "the PR's checks haven't passed"  # the status line's words for a merge or ready held by its checks


def _beside(
    side: list[tuple[str, Callable[[], tuple[str, Said] | None]]],
) -> Callable[[], tuple[str, Said, str] | None]:
    """Starts each read beside the checks' (what holds it, and the read: (the status line's words, why) or None), each
    in its own thread; the answer waits for them all, then gives the first that holds, in the order given, as hold()
    returns it."""
    got: list[tuple[str, Said] | None] = [None] * len(side)

    def run(i: int, what: str, f: Callable[[], tuple[str, Said] | None]) -> None:
        try:
            got[i] = f()
        except Exception:  # written down; this read then holds nothing, and the checks' own read still decides
            import agentio

            agentio.trace(f"mergegate {what}")

    runs = [threading.Thread(target=run, args=(i, what, f)) for i, (what, f) in enumerate(side)]
    for th in runs:
        th.start()

    def answer() -> tuple[str, Said, str] | None:
        for th in runs:
            th.join()
        return next(((side[i][0], g[1], g[0]) for i, g in enumerate(got) if g), None)

    return answer


def _checks_held(words: str) -> tuple[str, Said, str]:
    """A merge or mark-ready held for its PR's checks: the status line's words, what Claude is told, the person's line."""
    import rulebook

    return "checks", rulebook.held("R-merge-checks", words), CHECKS_LINE


def _unreviewed_hold(
    verb: str, named: str, args: list[str], gh: str, where: str | None, passed: dict[str, str] | None = None
) -> tuple[str, Said] | None:
    """(the status line's words, what Claude is told) while the PR's description has no `## Review` part, else None,
    with passed told the review was read."""
    import rulebook

    gap = unreviewed(gh, args, where)
    if gap:
        return "it hasn't been reviewed", rulebook.held("R-pr-review", review_ask(verb, named, args, gap))
    if passed is not None:
        passed["review"] = "review written"
    return None


def _checks_say(
    gh: str,
    merge: tuple[str, list[str], str | None, bool, str | None],
    head_read: tuple[str | None, str],
    read: tuple[list[dict[str, str]] | None, bool, str],
    began: float,
    passed: dict[str, str] | None,
) -> tuple[str, Said, str] | None:
    """What hold() says of one merge or mark-ready (merge: as pinned() reads it) from its checks as read (checks():
    found, required, why) and, for a merge, its head (head_of: the commit, or None and why it couldn't be read), or None to
    let it run, with passed told what passed. began: when the hook started reading, for the time left."""
    import time

    verb, args, where, auto, pin = merge
    named = " ".join(args) or "this branch's PR"
    found, required, why = read
    head, head_why = head_read
    if verb == "merge" and head is None:
        return _checks_held(
            f"`gh pr {verb}` waits until Shabash can see which commit {named}'s checks ran on, and it couldn't read "
            f"its head: {head_why}. Run `gh pr view {named}` and fix what it says, then try again."
        )
    if found == [] and verb == "merge":
        early = fresh(gh, args, where, max(0.5, GH_SECONDS - (time.monotonic() - began)))
        if early:
            return _checks_held(f"`gh pr {verb}` waits for {named}'s checks: {early} Then try again.")
        loose = unpinned(named, pin, str(head))
        if loose:
            return _checks_held(loose)
        if passed is not None:
            passed["checks"] = "the PR has no checks"
        return None
    if found is None:
        return _checks_held(
            f"`gh pr {verb}` waits until Shabash can see {named}'s checks pass, and it couldn't read them: "
            f"{why}. Run `gh pr checks {named}` and fix what it says, then try again."
        )
    if verb == "merge" and auto and required:
        if passed is not None:
            passed["checks"] = "GitHub waits for its required checks"
        return None
    holds = READY_WAIT if verb == "ready" else WAIT
    waiting = [f"{c['name']} {WAIT[c['bucket']]}" for c in found if c["bucket"] in holds]
    if waiting:
        return _checks_held(
            f"`gh pr {verb}` waits for {named}'s checks: {', '.join(waiting)}. A failed check is fixed on the "
            f"branch and pushed; for one still running, run `{' '.join(['gh pr checks', *args, '--watch'])}` "
            "in the background, since checks can take longer than a command is allowed to run. Then try again."
        )
    loose = unpinned(named, pin, head) if head else None
    if loose:
        return _checks_held(loose)
    if passed is not None and found:
        passed["checks"] = "checks passed"
    return None


def hold(
    command: str,
    gh: str,
    cwd: str | None,
    waits: bool = True,
    review: bool = False,
    stage: str | None = None,
    passed: dict[str, str] | None = None,
    event: Event | None = None,
) -> tuple[str, Said, str] | None:
    """(what holds it, "checks", "review" or "stage"; why, as Claude is told; and the status line's few words) when this
    command must wait, or None to let it run: every `gh pr merge` or `gh pr ready` in it is held, with
    waits (the checks-before-merge block), while that PR's checks (the required ones, where the repo sets them) failed or were cancelled,
    a merge also while they haven't finished, and either while they couldn't be read; and, with review (the review-first block),
    while its description has no `## Review` part. A --auto merge on a repo with required checks goes through the
    checks: GitHub waits for them itself. With stage (the home folder, given for every merge), a merge is also held
    as "stage" when the person's Settings or the PR's stage keep it from Claude, or, into the default branch, while the
    chat (event: the hook's) hasn't passed the person's checks before a merge there since its last edit
    (mergestage.py), each by its own block; the checks wait only with waits (the checks-before-merge block). Neither is held for the PR's size: that's asked once, at create (sizegate.py).
    passed, for a merge let through: what was read and passed, by kind ("checks", "review"), for its line."""
    import time

    for verb, args, where, auto, pin in pinned(command, cwd):
        staged = stage is not None and verb == "merge"
        waits_here = waits  # the checks-before-merge block alone: the stage's blocks don't wait for checks (blocks.py)
        began = time.monotonic()
        named = " ".join(args) or "this branch's PR"
        # the review and the stage are read while the checks are, their reads ending by the same deadline:
        # the hook stays inside the 5 seconds Claude Code gives it, past which the command would run unheld
        side: list[tuple[str, Callable[[], tuple[str, Said] | None]]] = []
        if staged:
            import mergestage

            side.append(("stage", partial(mergestage.held, args, gh, where, str(stage), began + GH_SECONDS, event)))
        if review:
            side.append(("review", partial(_unreviewed_hold, verb, named, args, gh, where, passed)))
        beside = _beside(side)
        pins = waits_here and verb == "merge"
        # the head before the checks: the checks then read are for it or a later commit, which the pin keeps from merging
        head, head_why = head_of(gh, args, where) if pins else (None, "")  # a mark-ready merges nothing: no pin
        left = max(0.5, GH_SECONDS - (time.monotonic() - began))
        found, required, why = checks(gh, args, where, left) if waits_here else ([], False, "")
        held_beside = beside()
        if held_beside:
            return held_beside
        if not waits_here:
            continue
        said = _checks_say(gh, (verb, args, where, auto, pin), (head, head_why), (found, required, why), began, passed)
        if said:
            return said
    return None
