"""Hold a PR's merge or mark-ready until its checks pass, and until it's reviewed where asked.

A merge waits for its checks where the person added the checks-before-merge block for the repo (blocks.py; there is
none until they add it): `gh pr merge` is refused while the PR's checks on GitHub failed, were cancelled or haven't
finished, and `gh pr ready` while they failed or were cancelled. A command like `gh pr checks 55 | tail -3; gh pr
merge 55 --merge` prints a failed check and still merges in the same command, so the merge itself is held. GitHub's
own required checks need GitHub Pro on a private repo, so Shabash holds the merge itself.

Fitted to how teams differ:
- a repo that sets required checks waits only on those, as GitHub does: a coverage check or preview deploy that's
  allowed to fail doesn't hold the merge. A repo with none (any private repo on GitHub's free plan) waits on all.
- `gh pr ready` doesn't wait on checks still running: many teams' CI only starts once a PR is ready, so it would never
  be marked ready.
- `gh pr merge --auto` goes through on a repo with required checks: GitHub waits for them before it merges, and a merge
  queue only takes a PR whose required checks passed. With none, GitHub could merge at once, so it's held.
- the checks are read from `gh pr checks`' plain output, not `--json`, which gh 2.36 doesn't have: read with `--json`,
  every merge on an older gh would be held as unreadable.

Read from GitHub through the person's own `gh` (trust rule 1: their PRs and CI), at the path Setup saved (rule 2).
A repo with no checks has nothing to wait for, once the PR hasn't changed for levers.CHECKS_START_SECONDS: right
after a push GitHub hasn't listed the checks yet, so a PR merged seconds after it opened would skip them. When the
checks can't be read (signed out, offline), the merge waits too, and the refusal says why: a result not seen isn't a
pass. A merge Claude makes another way (`gh api`, curl, GitHub's MCP tool) is refused by mergeroutes.py, so it comes
here; one on GitHub's website is the person's own.

A PR is reviewed before it's ready where the person added the review-first block for the repo: `gh pr ready` and `gh
pr merge` are also held while the PR's description has no `## Review` part, the part Shabash's PR reviewer agent
returns (reviewstep.review_step). That covers a draft PR Done opened outside any chat: it's reviewed before it's
marked ready. In a repo that runs Claude Code Review, its finished review of the PR's head counts too: it's asked for
only when the description has none (claude_reviewed). The description is read from GitHub at the same time as the
checks, so the hook waits for one answer, not two; for a merge the checks wait on, it comes in the same `gh pr view`
as the PR's head.

before_tool.held calls hold(); a command without `gh pr` in it costs one string test."""

from __future__ import annotations

import base, levers, os, re, subprocess, threading
from functools import partial

TYPE_CHECKING = False  # typing is for the type checker only: this runs on every merge Claude makes
if TYPE_CHECKING:
    from chat_place import OnGitHub
    from typing import Callable, Iterable, Literal

    from rulebook import Said, Yes
    from session_types import Event

    GhFailure = Literal["", "timeout", "start"]  # gh answered; it didn't in the time it had; it couldn't start

import chat_lines  # the person's words for each hold
import ghsteps  # the `gh pr` steps a command runs
import programruns  # the gh runs, and why (a copy of the engine's)
from ghsteps import NOWHERE, XARGS
import shwords  # a command's words as shlex reads them, in one pass (a copy of the engine's)

# Claude's command split into the commands it runs, wherever one starts: after ;, &&, ||, a pipe or a new line
SEGMENTS = re.compile(r"&&|\|\||[;|\n]")
# GitHub's buckets for a check (the second column of `gh pr checks`): the ones a merge waits on, and `gh pr ready`
WAIT = {"fail": "failed", "cancel": "was cancelled", "pending": "hasn't finished"}
READY_WAIT = ("fail", "cancel")
BUCKETS = {*WAIT, "pass", "skipping"}
# gh's flags for `pr merge` and `pr ready`: those that take a value, so it isn't mistaken for the PR, and the others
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
ALONE = {"-d", "-m", "-r", "-s", "-h", "--delete-branch", "--merge", "--rebase", "--squash", "--help", "--admin", "--auto", "--disable-auto", "--undo"}  # fmt: skip
WRITTEN = re.compile(r"[\w.-]+/[\w.-]+")  # owner/name written out
ANY_FOLDER = re.compile(r"https?://")  # a PR's link: the same PR from any folder
GH_SECONDS = levers.HOOK_GH_SECONDS  # the backstop for reading the checks on GitHub, inside the hook's 5 seconds
# the review's part in a PR's description, as the reviewer agent writes it: its own heading line
REVIEWED = re.compile(r"^## Review[ \t]*$", re.M)
NEXT_HEADING = re.compile(r"^#{1,2} ", re.M)  # where the part ends: the next heading of its level or above
# Claude Code Review's check on a commit, by its name and the Claude GitHub App's ID: a repo's own job may share the name
CLAUDE_REVIEW = "Claude Code Review"
CLAUDE_RUNS = "repos/{repo}/commits/{head}/check-runs?check_name=Claude%20Code%20Review&app_id=1236702"
# whether one of them finished: its last line counts its findings, for programs to read, and one that failed, timed out,
# was declined or left important findings open has no such line (code.claude.com/docs/en/code-review-pull-requests).
# gh reads it, so what the review found never reaches Shabash
CLAUDE_FINISHED = (
    '[.check_runs[].output.text // "" | split("\\n") | last // "" | test("^<!-- bughunter-severity: .* -->$")] | any'
)
PR_LINK = re.compile(r"https://([^/]+)/([\w.-]+/[\w.-]+)/pull/\d+")
REVIEW_FIELDS = ("body", "headRefOid", "url")  # its description, and where its check is


def segment_words(command: str) -> list[list[str]]:
    """List the words of each command in a shell command, without any variables set before it.

    The words of each command in a shell command (SEGMENTS), with any VAR=value before it taken off."""
    out = []
    for seg in SEGMENTS.split(command):
        try:
            words = shwords.split_words(seg)
        except ValueError:  # an open quote: the part we can read is still checked
            words = seg.split()
        while words and "=" in words[0] and not words[0].startswith("-"):
            words = words[1:]  # VAR=value before the command
        out.append(words)
    return out


def _steps(command: str, cwd: str | None, github: OnGitHub | None) -> list[tuple[list[str], tuple[str | None, ...]]]:
    """List each PR merge and mark-ready a command line runs, with the folders it may run in.

    (its words from the verb on; the folders it may run in) for each `gh pr merge` and `gh pr ready` a command line
    runs, however it's written (ghsteps.py): the one reading of them. github: given by a hold, which judges each step by
    the folder it runs in: a merge whose own command names another ticked repo is left out there
    (OnGitHub.judged_there), as that repo's own blocks judge it (outside). Any other stays, and so does one with a word
    that isn't understood, as it may name the folder's own repo. A GH_REPO set anywhere but right before gh may be gone
    when the merge runs, so it never leaves one out, and the PR it would name in another ticked repo isn't taken as the
    merge's."""
    out = []
    for words, places, repos in ghsteps.steps(command, cwd):
        if github and words[0] == "merge":
            own = [words[0], *words[2:]] if repos else words
            pick, repo, _, _ = _arguments(own) if _understood(own) else ([], [], False, None)
            named = repo_named(pick + repo)
            set_before = None if named or not repos else repo_named(words[1:2])
            there = [f for f in places if _judged_there(github, cwd if _unknown(f) else f, named or set_before)]
            if there and set_before:
                words = [words[0], f"--repo={ghsteps.ANY_REPO}", *words[2:]]
            elif there:
                places = tuple(f for f in places if f not in there)
        if places:
            out.append((words, places))
    return out


def _judged_there(github: OnGitHub, folder: str | None, repo: str | None) -> bool:
    return repo is not None and github.judged_there(folder, repo)


def pr_steps(
    command: str, cwd: str | None = None, github: OnGitHub | None = None
) -> list[tuple[list[str], str | None]]:
    """List each PR merge and mark-ready a command line runs, with the one folder it runs in.

    (its words from the verb on, ["merge", "55", "-R", "o/r"]; the folder it runs in, NOWHERE when that may be one of
    several) for each `gh pr merge` and `gh pr ready` a command line runs (_steps)."""
    return [(words, places[0] if len(places) == 1 else NOWHERE) for words, places in _steps(command, cwd, github)]


def steps_in(command: str, cwd: str | None = None, github: OnGitHub | None = None) -> set[str]:
    """Say which of merge and mark-ready a command line runs.

    Which of merge and ready a command line runs (_steps)."""
    return {step[0] for step, _ in _steps(command, cwd, github)} & {"merge", "ready"}


def not_given(args: list[str], folder: str | None) -> bool:
    """Tell whether which PR a step is for is something only the shell knows as it runs.

    Whether which PR a step is for is something only the shell knows as it runs: a loop's $n, a $(...), what xargs
    adds, or a `cd` to a folder in a variable or one that may not have run."""
    return any("$" in a or "`" in a for a in args) or _unknown(folder)


def _unknown(folder: str | None) -> bool:
    return folder == NOWHERE


def placed(command: str, cwd: str | None, github: OnGitHub | None = None) -> list[tuple[str, str | None]]:
    """List each folder a command's merges and mark-readies may run in, with the step.

    (verb, folder) for each folder a command's merges and readies may run in, the command's own for one only the shell
    knows: what the person chose for any of those repos holds it. github: as _steps."""
    found = ((words[0], places) for words, places in _steps(command, cwd, github) if words[0] in ("merge", "ready"))
    return list(dict.fromkeys((verb, cwd if _unknown(p) else p) for verb, places in found for p in places))


def folders(command: str, cwd: str | None, github: OnGitHub | None = None) -> list[str | None]:
    """List each folder a command's merges and mark-readies may run in.

    Each folder a command's merges and readies may run in (placed); the command's own for a command with none."""
    return [f for _, f in placed(command, cwd, github)] or [cwd]


def repo_named(args: list[str]) -> str | None:
    """Read the repo on GitHub that a step's arguments name, or None where they name none.

    The repo on GitHub, owner/name, that a step's arguments name (pinned): in its PR's link, else in its -R or GH_REPO,
    written any way gh takes one. None where they name none, or one only the shell knows (dana/$R)."""
    import ghrepo

    said = args[0] if args and ANY_FOLDER.match(args[0]) else ""
    if not said and any(a.startswith(("-R", "--repo")) for a in args):
        said = re.sub(r"^(--repo=|-R=?)", "", args[-1])
    if said and "://" not in said and "@" not in said:
        said = ("https://github.com/" if said.count("/") == 1 else "https://") + said
    named = ghrepo.parse_github(said)
    return named if named and WRITTEN.fullmatch(named) else None


def named_in(repo: str | None, runs: Iterable[str | None], github: OnGitHub) -> list[str]:
    """List the ticked folders whose blocks hold a merge that names a repo from another folder.

    The ticked folders whose blocks hold a merge that names repo, for one that may run in runs, since a merge may
    name its repo from another folder: each ticked copy of it, so the stricter choices win. None where it runs in a
    copy of that repo, whose own blocks hold it there, nor for a repo no ticked folder is of."""
    import chat_place

    there = github.folders(repo) if repo else []
    places = [chat_place.repo_at(f, github.home) for f in runs] if there else []
    return [] if all(w and os.path.realpath(w.folder) in there for w in places) else there


def outside(command: str, cwd: str | None, github: OnGitHub) -> list[tuple[str, str]]:
    """List each merge in a command that names a ticked repo and runs outside it, with its folder.

    (the merge alone, a folder whose blocks hold it) for each `gh pr merge` in a command that names a
    ticked repo on GitHub and runs outside it (named_in), or may: by a GH_REPO that may not be the one it gets, or by a
    variable the line writes the repo into (ghsteps.spellings)."""
    import shlex

    out: list[tuple[str, str]] = []
    for words, places, repos in ghsteps.steps(command, cwd):
        runs = [cwd if _unknown(f) else f for f in places]
        for each in repos or [""] if words[0] == "merge" else []:
            alone = [f"--repo={each}" if each and w == f"--repo={ghsteps.ANY_REPO}" else w for w in words]
            pick, repo, _, _ = _arguments(alone)
            said = "\n".join(pick + repo)  # the words that name its repo, one a line
            names = github.names() if "$" in said else ()  # asked only where a variable may spell one
            for spelled in ghsteps.spellings(said, command, names, "--repo={}"):
                there = named_in(repo_named(spelled.split("\n") if spelled else []), runs, github)
                out += [(f"gh pr {shlex.join(alone)}", f) for f in there]
    return list(dict.fromkeys(out))


def merges(command: str, cwd: str | None = None) -> list[tuple[str, list[str], str | None, bool]]:
    """List each PR merge and mark-ready in a shell command, with what names its PR.

    [(verb, arguments to name the same PR, the folder it runs in, whether it's --auto)] for each `gh pr merge` or
    `gh pr ready` in a shell command (pr_steps): the PR's number, URL or branch if given, -R/--repo if given, and the
    folder after any `cd` before it in the same command."""
    return [m[:4] for m in pinned(command, cwd)]


def pinned(
    command: str, cwd: str | None = None, github: OnGitHub | None = None
) -> list[tuple[str, list[str], str | None, bool, str | None]]:
    """List each merge with the commit it pins its PR's head to, or None.

    merges(), each with the commit its --match-head-commit names, or None. github: as _steps."""
    out = []
    for words, folder in pr_steps(command, cwd, github):
        if words[0] not in ("merge", "ready"):
            continue
        pick, repo, auto, head = _arguments(words)
        named = pick and (ANY_FOLDER.match(pick[0]) or repo and pick[0].isdigit())
        out.append((words[0], pick + repo, cwd if named and _unknown(folder) else folder, auto, head))
    return out


def _read(words: list[str]) -> tuple[list[tuple[str, str, list[str]]], list[str], bool]:
    """Read a merge's or mark-ready's words as gh reads them.

    A merge's or ready's words, after its verb, as gh reads them: each flag, with its value and how it's written; the
    words that are no flag's; and whether every flag is one of gh's. Short flags can be joined (-sd), the last with its
    value after it or joined to it (-sR o/r, -sRo/r, -sR=o/r)."""
    flags: list[tuple[str, str, list[str]]] = []
    given: list[str] = []
    known = True
    rest = iter(words[1:])
    for w in rest:
        if w == "--":
            given += rest
        elif w.startswith("--"):
            name, eq, value = w.partition("=")
            known = known and name in VALUED | ALONE
            after = [next(rest, "")] if name in VALUED and not eq else []
            flags.append((name, after[0] if after else value, [w, *after]))
        elif w.startswith("-") and len(w) > 1:
            n = next((n for n, letter in enumerate(w[1:], 1) if f"-{letter}" not in ALONE), len(w))
            flags += [(f"-{letter}", "", [f"-{letter}"]) for letter in w[1:n]]
            name, value = "-" + w[n : n + 1], w[n + 1 :]
            if name in VALUED:
                after = [] if value else [next(rest, "")]
                flags.append((name, after[0] if after else value.removeprefix("="), [name + value, *after]))
            known = known and (name in VALUED or n == len(w))
        else:
            given.append(w)
    return flags, given, known


def _understood(words: list[str]) -> bool:
    """Tell whether a merge's words can only name the repo they seem to.

    Whether a merge's words can only name the repo they seem to: none is the shell's to fill in, or a flag gh hasn't (it
    may take the next word), and one at most is the PR."""
    _, given, known = _read(words)
    return known and len(given) < 2 and not not_given(words, None)


def _arguments(words: list[str]) -> tuple[list[str], list[str], bool, str | None]:
    """Read which PR and repo a merge's words name, whether it's automatic, and its pinned commit.

    (which PR, which repo, each [] where a merge's or ready's words don't say; whether it's --auto; the commit its
    --match-head-commit names). The last of a flag given twice is gh's."""
    flags, given, _ = _read(words)
    last = {name: (value, written) for name, value, written in flags}
    repo = next((written for name, _, written in reversed(flags) if name in ("-R", "--repo")), [])
    head = last["--match-head-commit"][0] if "--match-head-commit" in last else None
    return [XARGS] if XARGS in given else given[:1], repo, last.get("--auto", ("", []))[1] == ["--auto"], head


ADMIN_REFUSED = (
    "Never merge with `--admin`: it goes past GitHub's own rules for the branch (a required review or check). Run "
    "`gh pr merge` without `--admin`; if GitHub's rules still hold the PR, tell the person what they wait on."
)


def admin_held(yes: Yes, command: str, cwd: str | None = None, github: OnGitHub | None = None) -> Said | None:
    """Refuse an admin merge anywhere in a shell command, else None.

    The refusal of a `gh pr merge --admin` anywhere in a shell command (docs/SETTINGS.md Y1), else None;
    before_tool runs it where the person added the checks-before-merge block for the repo (blocks.py). Read without
    GitHub: the flag alone says it."""
    if not any(_admin_merge(step) for step, _ in pr_steps(command, cwd, github)):
        return None
    return yes.refuse(ADMIN_REFUSED)


ADMIN_OFF = {"false", "f", "0"}  # the values gh (Go's ParseBool) reads as false: `--admin=false` merges as usual


def _admin_merge(step: list[str]) -> bool:
    """Tell whether a step is a merge with the admin flag on.

    Whether a pr_steps step is a merge with --admin on: --admin, or --admin=<a value gh reads as true>."""
    if step[0] != "merge":
        return False
    for w in step[1:]:
        name, eq, value = w.partition("=")
        if name == "--admin" and (not eq or value.lower() not in ADMIN_OFF):
            return True
    return False


NOT_GIVEN = (
    "Shabash has to read this PR on GitHub first, and the command doesn't say which PR: the shell fills it in as it runs. "
    "Run `gh pr {verb} <the PR's number>` on its own for each PR, with the number written out, from the repo's folder."
)
NOT_WHERE = (
    "Shabash has to read this PR on GitHub first, and the command doesn't say for sure which repo the PR is in. "
    "Run `gh pr {verb} <the PR's number> -R <owner/repo>`, or run it on its own from the repo's folder."
)


class GhAnswer:
    """Keep what one run of gh gave, or why it gave no answer.

    What one run of gh gave: its exit code and output, or the failure that kept it from answering (failed, with the
    system's reason when it couldn't start). Each caller words what it read; why() is the words most of them share."""

    __slots__ = ("code", "out", "err", "failed", "strerror")

    def __init__(
        self, code: int = 0, out: str = "", err: str = "", failed: GhFailure = "", strerror: str | None = None
    ) -> None:
        self.code, self.out, self.err, self.failed, self.strerror = code, out, err, failed, strerror

    def why(self) -> str:
        """Say why gh gave no answer, in the words the merge holds use.

        Why gh gave no answer, in the words the merge holds say it ("" when it answered)."""
        if self.failed == "timeout":
            return f"GitHub didn't answer within {GH_SECONDS} seconds, which all the merges in one command share"
        return f"`gh` couldn't start ({self.strerror})" if self.failed == "start" else ""

    def said(self) -> str:
        """The first line gh printed, its error before its output, "" when it printed nothing."""
        lines = (self.err or self.out).strip().splitlines()
        return lines[0] if lines else ""


def asks_github(home: str) -> bool:
    """Tell whether a hook may ask GitHub anything.

    Whether a hook may ask GitHub anything: the person's yes in Setup, not taken back in Settings. That yes is for this
    Mac's Shabash and never leaves it, so a cloud session or their own server, whose home has the choices the cloud hook
    fetched (cloud_hook.CHOICES_KEPT), isn't held to it."""
    import flags, own

    return flags.github_yes(home) or own.is_path_there(os.path.join(home, "choices.json"))


def gh_path(home: str) -> str | None:
    """Find the gh a hook may run, or None when GitHub is off or gh isn't found.

    The gh a hook may run, or None: GitHub is off (asks_github), or gh isn't where Setup saved it. Every hook that
    runs gh gets its path here, so none runs it once the person turned GitHub off."""
    import programpaths

    return programpaths.find_program("gh") if asks_github(home) else None


def gh_answer(gh: str, argv: list[str], cwd: str | None, seconds: float) -> GhAnswer:
    """Run gh once, recorded as a GitHub read, within the seconds left.

    gh run once with argv in cwd (none: the hook's folder), recorded as a GitHub read, given seconds to answer:
    with none left, gh isn't run."""
    if seconds <= 0:
        return GhAnswer(failed="timeout")
    try:
        r = programruns.run_process(
            [gh, *argv], "github", cwd=cwd or None, capture_output=True, text=True, timeout=seconds
        )
    except subprocess.TimeoutExpired:
        return GhAnswer(failed="timeout")
    except OSError as failed:  # gh missing or not runnable
        return GhAnswer(failed="start", strerror=failed.strerror)
    return GhAnswer(r.returncode, r.stdout or "", r.stderr or "")


def rows(text: str) -> list[dict[str, str]]:
    """Read the checks in gh's piped output, one row each.

    The checks in `gh pr checks`' piped output, one tab-separated row each: name, bucket, time, link, note."""
    out = []
    for line in text.splitlines():
        cols = line.split("\t")
        if len(cols) > 1 and cols[1] in BUCKETS:
            out.append({"name": cols[0], "bucket": cols[1]})
    return out


def checks(
    gh: str, args: list[str], cwd: str | None, seconds: float = GH_SECONDS
) -> tuple[list[dict[str, str]] | None, bool, str]:
    """Read a PR's checks as GitHub reports them, and whether they're only the required ones.

    The PR's checks as GitHub reports them, whether they're only the ones the repo requires, and why they couldn't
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
        base.start_thread(th)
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


# what a merge reads of its PR before the checks: the head the pin names, and when the PR last changed, for a PR with
# no checks listed yet (fresh_in). One `gh pr view` asks for both, and for the description too when the review is on
HEAD_FIELDS = ("headRefOid", "updatedAt")


class PrView:
    """Keep what GitHub answered about one PR in one read.

    It's the run of `gh pr view --json`, and the JSON object it printed (None when it printed none: gh's own
    error isn't JSON)."""

    __slots__ = ("answer", "facts")

    def __init__(self, answer: GhAnswer) -> None:
        self.answer = answer
        self.facts = None if answer.failed else _object(answer.out)  # read whatever gh's exit code


def _object(text: str) -> dict[str, object] | None:
    """Read the JSON object in a text, or None when it isn't one."""
    import json

    try:
        got = json.loads(text)
    except ValueError:
        return None
    return got if isinstance(got, dict) else None


def pr_view(gh: str, args: list[str], cwd: str | None, fields: Iterable[str], seconds: float) -> PrView:
    """Read the named fields of a PR in one call to GitHub.

    It's one `gh pr view --json`. seconds: what's left of the hook's time."""
    return PrView(gh_answer(gh, ["pr", "view", *args, "--json", ",".join(fields)], cwd, seconds))


def fresh_in(view: PrView) -> str | None:
    """Say why a PR with no checks reported may still get some, or None.

    Why a PR with no checks reported may still get some, or None, from a view with updatedAt: it changed (a push)
    less than levers.CHECKS_START_SECONDS ago, or when it changed couldn't be read."""
    import datetime

    a, facts = view.answer, view.facts or {}
    if a.failed == "timeout":
        return "GitHub didn't answer in time, so it isn't known whether they have started."
    if a.failed:
        return f"none are reported, and `gh` couldn't start ({a.strerror}) to say when it last changed."
    try:
        when = facts.get("updatedAt")
        at = base.parse_iso(when if isinstance(when, str) else "")
        if at.tzinfo is None:
            raise ValueError("no zone")  # GitHub's times are UTC: one without a zone isn't its answer
    except ValueError:  # not the PR's answer: gh's error instead
        return f"none are reported, and when it last changed couldn't be read ({a.said() or 'no answer'})."
    age = (datetime.datetime.now(datetime.timezone.utc) - at).total_seconds()
    if age < levers.CHECKS_START_SECONDS:
        return (
            f"none are reported yet, and it changed {int(age)} seconds ago: GitHub may not have started them. "
            "Wait a minute."
        )
    return None


def head_in(view: PrView) -> tuple[str | None, str]:
    """Say which commit the PR's branch is at on GitHub, or why that couldn't be read.

    The commit, from a view with headRefOid, else (None, why)."""
    a = view.answer
    if a.failed:
        return None, a.why()
    if view.facts is None or "headRefOid" not in view.facts:  # not the PR's answer: gh's error instead
        return None, a.said() or "gh gave no answer"
    head = view.facts["headRefOid"]
    return (head, "") if isinstance(head, str) and head else (None, "GitHub named no head commit")


def unpinned(named: str, pin: str | None, head: str) -> str | None:
    """Say why a merge whose checks passed must name the head commit, or None.

    Why a merge whose checks passed on head must name it, else None: `--match-head-commit` makes GitHub merge that
    commit or nothing, so a push after the checks were read can't merge unchecked. Checking the head again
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


def unreviewed(view: PrView) -> tuple[bool, str] | None:
    """Say whether a PR's description lacks its review, and whether it could be read.

    None when the PR's description (a view with body) has its `## Review` part, else (read, why): read is True when the
    description was read and has none, False when it couldn't be read (a result not seen isn't a pass)."""
    a = view.answer
    if a.failed:
        return False, a.why()
    if view.facts is None or "body" not in view.facts:  # not the PR's answer: gh's error instead
        return False, a.said() or "gh gave no answer"
    body = view.facts["body"]
    return reviewed(body if isinstance(body, str) else "")


def reviewed(body: str) -> tuple[bool, str] | None:
    """Say why a PR's description has no review with words in it, or None when it has one.

    None when a PR's description has its `## Review` part with words in it, else why not: a bare heading isn't a
    review, or Claude could pass the hold by writing the heading alone. Any reviewer's words
    count, the person's own reviewer agent's included, so no format is asked for."""
    parts = [NEXT_HEADING.split(body[m.end() :], 1)[0] for m in REVIEWED.finditer(body)]
    if not parts:
        return True, "its description has no `## Review` part"
    # any one with words: an empty one a template left above the reviewer's doesn't hold it
    return None if any(p.strip() for p in parts) else (True, "its description's `## Review` part is empty")


def claude_reviewed(view: PrView, gh: str, cwd: str | None, seconds: float) -> tuple[bool, str]:
    """Say whether Claude Code Review finished on the PR's head, and why when that couldn't be read.

    view has REVIEW_FIELDS. (True, "") when it did, (False, "") when it didn't or the repo doesn't run it. Its check
    ends neutral whether it reviewed or failed, so what it wrote is read rather than how it ended."""
    facts = view.facts or {}
    link, head = PR_LINK.match(str(facts.get("url") or "")), facts.get("headRefOid")
    if not link or not head:
        return False, "GitHub didn't say where the PR is"
    path = CLAUDE_RUNS.format(repo=link[2], head=head)
    a = gh_answer(gh, ["api", "--hostname", link[1], path, "--jq", CLAUDE_FINISHED], cwd, seconds)
    if a.failed:
        return False, a.why()
    said = a.out.strip()
    if said not in ("true", "false"):  # not the checks: gh's error instead
        return False, a.said() or "gh gave no answer"
    return said == "true", ""


def review_ask(verb: str, named: str, args: list[str], gap: tuple[bool, str]) -> str:
    """Tell Claude what to do when the review holds the command.

    What Claude is told when the review holds the command (gap, from unreviewed): run the reviewer and put its part
    in the description, or, when the description couldn't be read, why."""
    import reviewstep

    read, why = gap
    if not read:
        return (
            f"`gh pr {verb}` waits until Shabash can see {named} was reviewed, and its description couldn't be read: "
            f"{why}. Run `{' '.join(['gh pr view', *args])}` and fix what it says, then try again."
        )
    return (
        f"`gh pr {verb}` waits for {named}'s review: {why}. To review it, {reviewstep.review_run()} (`gh pr edit "
        f"--body-file`). Where the repo runs {CLAUDE_REVIEW}, its finished review counts instead. Then try again."
    )


def _tried(what: str, f: Callable[[], tuple[str, Said] | None]) -> tuple[str, Said] | None:
    """Give what f holds, or None when it fails.

    The failure is written down, and the checks' own read still decides.
    """
    try:
        return f()
    except Exception:
        import agentio

        agentio.trace(f"mergegate {what}")
        return None


def _beside(
    side: list[tuple[str, Callable[[], tuple[str, Said] | None]]],
) -> Callable[[], tuple[str, Said, str] | None]:
    """Start each read beside the checks' read, each in its own thread, and wait for them all.

    Starts each read beside the checks' (what holds it, and the read: (the status line's words, why) or None), each
    in its own thread; the answer waits for them all, then gives the first that holds, in the order given, as hold()
    returns it."""
    got: list[tuple[str, Said] | None] = [None] * len(side)

    def run(i: int, what: str, f: Callable[[], tuple[str, Said] | None]) -> None:
        got[i] = _tried(what, f)

    runs = [threading.Thread(target=run, args=(i, what, f)) for i, (what, f) in enumerate(side)]
    for th in runs:
        base.start_thread(th)

    def answer() -> tuple[str, Said, str] | None:
        for th in runs:
            th.join()
        return next(((side[i][0], g[1], g[0]) for i, g in enumerate(got) if g), None)

    return answer


def _checks_held(yes: Yes, words: str) -> tuple[str, Said, str]:
    """Give a merge or mark-ready held for its PR's checks.

    A merge or mark-ready held for its PR's checks: the status line's words, what Claude is told, the person's line."""
    return "checks", yes.refuse(words), chat_lines.CHECKS


def _unreviewed_hold(
    yes: Yes,
    verb: str,
    named: str,
    args: list[str],
    gh: str,
    where: str | None,
    until: float,
    passed: dict[str, str] | None = None,
) -> tuple[str, Said] | None:
    """Read the PR's description and hold a step while it has no review, else None.

    As _review_said, reading the description on its own. until: the hook's deadline (hold)."""
    import time

    view = pr_view(gh, args, where, REVIEW_FIELDS, until - time.monotonic())
    return _review_said(yes, (verb, named, args), view, gh, where, until, passed)


def _review_said(
    yes: Yes,
    step: tuple[str, str, list[str]],
    view: PrView,
    gh: str,
    where: str | None,
    until: float,
    passed: dict[str, str] | None,
) -> tuple[str, Said] | None:
    """Hold a step while the PR has no review, else None.

    step: its verb, the PR as it's named, and its words. (the status line's words, what Claude is told) while the PR's
    description (view, with REVIEW_FIELDS) has no `## Review` part and Claude Code Review hasn't finished on its
    head, else None, with passed told which review was read."""
    import time

    gap, how = unreviewed(view), "review written"
    if gap and gap[0]:  # the description was read and has none
        done, unread_why = claude_reviewed(view, gh, where, until - time.monotonic())
        if done:
            gap, how = None, f"{CLAUDE_REVIEW} finished"
        elif unread_why:
            gap = True, f"{gap[1]}, and its {CLAUDE_REVIEW} check couldn't be read ({unread_why})"
    if gap:
        return "it hasn't been reviewed", yes.refuse(review_ask(*step, gap))
    if passed is not None:
        passed["review"] = how
    return None


def _no_checks_say(
    yes: Yes, args: list[str], pin: str | None, head: str, view: PrView, passed: dict[str, str] | None
) -> tuple[str, Said, str] | None:
    """Say whether a merge of a PR that shows no checks is held, or None to let it run.

    A PR pushed moments ago may not show its checks yet (fresh_in, from the view its head was read in), and a merge
    not pinned to the head read is held (unpinned)."""
    named = " ".join(args) or "this branch's PR"
    early = fresh_in(view)
    if early:
        return _checks_held(yes, f"`gh pr merge` waits for {named}'s checks: {early} Then try again.")
    loose = unpinned(named, pin, head)
    if loose:
        return _checks_held(yes, loose)
    if passed is not None:
        passed["checks"] = "the PR has no checks"
    return None


def _checks_say(
    yes: Yes,
    merge: tuple[str, list[str], str | None, bool, str | None],
    view: PrView | None,
    read: tuple[list[dict[str, str]] | None, bool, str],
    passed: dict[str, str] | None,
) -> tuple[str, Said, str] | None:
    """Say whether one merge or mark-ready is held, from its checks and its head as read.

    What hold() says of one merge or mark-ready (merge: as pinned() reads it) from its checks as read (checks():
    found, required, why) and, for a merge, the view its head was read in (HEAD_FIELDS; None for a mark-ready), or None
    to let it run, with passed told what passed."""
    verb, args, _, auto, pin = merge
    named = " ".join(args) or "this branch's PR"
    found, required, why = read
    head = None
    if view:
        head, head_why = head_in(view)
        if head is None:
            return _checks_held(
                yes,
                f"`gh pr {verb}` waits until Shabash can see which commit {named}'s checks ran on, and it couldn't read "
                f"its head: {head_why}. Run `gh pr view {named}` and fix what it says, then try again.",
            )
        if found == []:
            return _no_checks_say(yes, args, pin, head, view, passed)
    if found is None:
        return _checks_held(
            yes,
            f"`gh pr {verb}` waits until Shabash can see {named}'s checks pass, and it couldn't read them: "
            f"{why}. Run `gh pr checks {named}` and fix what it says, then try again.",
        )
    if verb == "merge" and auto and required:
        if passed is not None:
            passed["checks"] = "GitHub waits for its required checks"
        return None
    holds = READY_WAIT if verb == "ready" else WAIT
    waiting = [f"{c['name']} {WAIT[c['bucket']]}" for c in found if c["bucket"] in holds]
    if waiting:
        return _checks_held(
            yes,
            f"`gh pr {verb}` waits for {named}'s checks: {', '.join(waiting)}. A failed check is fixed on the "
            f"branch and pushed; for one still running, run `{' '.join(['gh pr checks', *args, '--watch'])}` "
            "in the background, since checks can take longer than a command is allowed to run. Then try again.",
        )
    loose = unpinned(named, pin, head) if head else None
    if loose:
        return _checks_held(yes, loose)
    if passed is not None and found:
        passed["checks"] = "checks passed"
    return None


def unread(
    command: str,
    cwd: str | None,
    home: str,
    waits: Yes | None,
    review: Yes | None,
    stage: Yes | None,
    github: OnGitHub | None = None,
) -> tuple[Said, str] | None:
    """Refuse a command the hold would ask GitHub about when there's no gh to ask with.

    (why, as the agent is told; the status line's few words) for a command hold() would ask GitHub about, when gh_path
    has no gh to ask with: refused, never let through unread. None when nothing in it would be asked about:
    no merge or ready in it (steps_in), or only the stage's holds, in a folder Shabash doesn't know (mergestage.held).
    github: as _steps."""
    steps = steps_in(command, cwd, github)
    asked = stage if stage and "merge" in steps and _known(command, cwd, home, github) else None
    if not steps:
        return None
    strictest = _strictest(waits, asked, review)
    if not strictest:
        return None
    if asks_github(home):
        why = (
            "Shabash has to read this PR on GitHub first, and it can't find `gh`. Ask the person to add its path in "
            "Shabash's Setup (Find them), then try again."
        )
        line = chat_lines.Card(chat_lines.NO_GH, ((chat_lines.NEXT, chat_lines.NO_GH_NEXT),))
    else:
        why = (
            "Shabash has to read this PR on GitHub first, and GitHub is off in Settings → Connections. Ask the person to "
            "turn it on there, then try again, or to do this step themselves."
        )
        line = chat_lines.Card(chat_lines.GITHUB_OFF, ((chat_lines.NEXT, chat_lines.GITHUB_OFF_NEXT),))
    return strictest[1].refuse(why), line


def _known(command: str, cwd: str | None, home: str, github: OnGitHub | None) -> bool:
    """Tell whether one of a command's PR steps runs in a repo Shabash knows.

    Whether one of command's `gh pr` steps runs in a repo Shabash knows."""
    import chat_place

    return any(chat_place.repo_at(f, home) for f in folders(command, cwd, github))


def _strictest(waits: Yes | None, stage: Yes | None, review: Yes | None) -> tuple[str, Yes] | None:
    """Give the strictest hold that's on for a PR that can't be read.

    (what holds it, as hold() names it; its rule's yes) for a PR that can't be read: the strictest of those on."""
    if waits:
        return "checks", waits
    if stage:
        return "stage", stage
    return ("review", review) if review else None


def _not_given_held(
    verb: str, args: list[str], waits: Yes | None, stage: Yes | None, review: Yes | None
) -> tuple[str, Said, str] | None:
    """Hold a command that doesn't say which PR or which repo, when a rule is on.

    hold()'s answer for a command that doesn't say which PR, or which repo: None with no rule on."""
    strictest = _strictest(waits, stage, review)
    if not strictest:
        return None
    which = not args or not_given(args[:1], None)  # args' first is the PR; given, only its repo isn't known
    why, short = (NOT_GIVEN, "which PR") if which else (NOT_WHERE, "which repo")
    return strictest[0], strictest[1].refuse(why.format(verb=verb)), "the command doesn't say " + short


def hold(
    command: str,
    gh: str,
    cwd: str | None,
    waits: Yes | None,
    review: Yes | None = None,
    stage: tuple[Yes, str] | None = None,
    passed: dict[str, str] | None = None,
    event: Event | None = None,
    began: float | None = None,
    github: OnGitHub | None = None,
) -> tuple[str, Said, str] | None:
    """Say what holds a command's PR merges and mark-readies, or None to let it run.

    (what holds it, "checks", "review" or "stage"; why, as Claude is told; and the status line's few words) when this
    command must wait, or None to let it run: every `gh pr merge` or `gh pr ready` in it is held, with
    waits (R-merge-checks' yes), while that PR's checks (the required ones, where the repo sets them) failed or were cancelled,
    a merge also while they haven't finished, and either while they couldn't be read; and, with review (R-pr-review's),
    while its description has no `## Review` part. A --auto merge on a repo with required checks goes through the
    checks: GitHub waits for them itself. With stage (R-merge-choices' yes and the home folder), a merge is also held
    as "stage" when the person's Settings or the PR's stage keep it from Claude, or, into the default branch, while the
    chat (event: the hook's) hasn't passed the person's checks before a merge there since its last edit
    (mergestage.py), each by its own block; the checks wait only with waits (the checks-before-merge block). Neither is held for the PR's size: that's asked once, at create (sizegate.py).
    passed, for a merge let through: what was read and passed, by kind ("checks", "review"), for its line.
    began: when before_tool.held started (monotonic seconds), now where it isn't given: every read of every PR in the command
    ends GH_SECONDS after it, since past the 5 seconds Claude Code gives the hook the command runs with nothing held.
    github: as _steps."""
    import time

    until = (time.monotonic() if began is None else began) + GH_SECONDS
    for verb, args, where, auto, pin in pinned(command, cwd, github):
        staged = stage if verb == "merge" else None
        if not_given(args, where):
            # the stage holds nothing in a folder Shabash doesn't know (mergestage.held)
            asked = staged[0] if staged and _known(command, cwd, staged[1], github) else None
            unsaid = _not_given_held(verb, args, waits, asked, review)
            if unsaid:
                return unsaid
            continue
        said = _pr_held(gh, (verb, args, where, auto, pin), waits, review, staged, passed, event, until)
        if said:
            return said
    return None


def _pr_held(
    gh: str,
    step: tuple[str, list[str], str | None, bool, str | None],
    waits: Yes | None,
    review: Yes | None,
    staged: tuple[Yes, str] | None,
    passed: dict[str, str] | None,
    event: Event | None,
    until: float,
) -> tuple[str, Said, str] | None:
    """Read one named PR's stage, review, head and checks at once, and say what holds its step, or None.

    step: as pinned() gives it. The reads all end by until, the hook's deadline."""
    import time

    verb, args, where, auto, pin = step
    named = " ".join(args) or "this branch's PR"
    pins = waits is not None and verb == "merge"
    # a merge's head is read with one `gh pr view`, and its description with it when the review is on
    folded = pins and review is not None
    # the review and the stage are read while the checks are, their reads ending by the same deadline
    side: list[tuple[str, Callable[[], tuple[str, Said] | None]]] = []
    if staged:
        import mergestage

        side.append(("stage", partial(mergestage.held, args, gh, where, staged[1], until, event)))
    if review and not folded:
        side.append(("review", partial(_unreviewed_hold, review, verb, named, args, gh, where, until, passed)))
    beside = _beside(side)
    # the head before the checks: the checks then read are for it or a later commit, which the pin keeps from merging
    # a mark-ready merges nothing: no pin
    fields = (*HEAD_FIELDS, "body", "url") if folded else HEAD_FIELDS
    view = pr_view(gh, args, where, fields, until - time.monotonic()) if pins else None
    found, required, why = checks(gh, args, where, until - time.monotonic()) if waits else ([], False, "")
    held_beside = beside()
    if held_beside:
        return held_beside
    if review and view and folded:  # the stage's hold comes first, as in _beside's order
        yes, seen = review, view
        said = _tried("review", lambda: _review_said(yes, (verb, named, args), seen, gh, where, until, passed))
        if said:
            return "review", said[1], said[0]
    if not waits:  # R-merge-checks' control alone: the stage's blocks don't wait for checks
        return None
    return _checks_say(waits, (verb, args, where, auto, pin), view, (found, required, why), passed)
