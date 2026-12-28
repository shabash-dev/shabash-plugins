"""What GitHub says about a pull request's checks, read into one word, and the failed ones by name.

The engine reads it through gitstate (rows, the pilot report); the Stop hook reads it from its plugin copy
(mac/build.sh) to see whether the PR on Claude's branch is failing, by the same rules as the row. A thread's
record reads a CI check's job from it too (pr_heads), so its plugin copies are the hooks' and the receipt's.
"""

from __future__ import annotations
import os
import own

TYPE_CHECKING = False  # the hints below are for a type checker: the Stop hook never loads typing
if TYPE_CHECKING:
    from typing import Callable, Iterable, Optional
    from typing_extensions import TypeGuard  # typing's own from 3.10
    from records_prs import CheckFailed, GhCheck, GhPR


def is_gh_pr(x: object) -> TypeGuard[GhPR]:
    """A PR as gh gives it: an object, with the fields gh was asked for in GitHub's types."""
    return isinstance(x, dict)


# a check's state while it hasn't finished ("": one with no state yet)
PENDING = frozenset({"PENDING", "QUEUED", "IN_PROGRESS", "WAITING", "REQUESTED", ""})


_NO_TIME = (
    "0001-01-01T00:00:00Z"  # what gh gives for a time that hasn't happened: a queued run's start, a running one's end
)
_NOT_BEGUN = "~"  # sorts after every ISO time: a run still to begin is the newest


def _began(c: GhCheck) -> str:
    """When a check's run began, as text that sorts by time.

    By its start, as gh pr checks picks a check's latest run: an old run can end after a newer one began. A run that
    gives no start is placed by when it was made, then by when it ended, and one still waiting to begin is the newest.
    """
    times = [t for t in (c.get("startedAt"), c.get("createdAt"), c.get("completedAt")) if t and t != _NO_TIME]
    waiting = (c.get("conclusion") or c.get("state") or c.get("status") or "").upper() in PENDING
    return times[0] if times else _NOT_BEGUN if waiting else ""


def keep_latest_runs(rollup: Iterable[GhCheck] | None) -> list[GhCheck]:
    """Each check's latest run only: a cancelled run that was re-run and passed isn't a failure any more."""
    by = {}  # type: dict[tuple[object, ...], tuple[str, GhCheck]]
    for c in rollup or []:
        key = (c.get("workflowName") or "", c.get("name") or c.get("context") or "")
        at = _began(c)
        if not key[1] or key not in by or at >= by[key][0]:
            by[key if key[1] else (id(c),)] = (at, c)
    return [c for _, c in by.values()]


def ci_state(rollup: Iterable[GhCheck] | None) -> str:
    """Sum up the checks of a PR or a run in one word.

    It's passing, failing, running, waiting (a required check never reported), none, or unknown. Passing only when
    every check passed, was skipped or ended neutral (GitHub counts a neutral result as passing for a required
    check): a state we don't know, a check that finished with no result included, is never read as passing.
    """
    return state_of_runs(keep_latest_runs(rollup))


def state_of_runs(runs: Iterable[GhCheck]) -> str:
    """Sum up the latest run of each check in one word.

    The words are ci_state's, for a caller that already has keep_latest_runs' answer."""
    states = [(c.get("conclusion") or c.get("state") or c.get("status") or "").upper() for c in runs]
    if not states:
        return "none"
    if any(s in ("FAILURE", "ERROR", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE") for s in states):
        return "failing"
    if any(s in PENDING for s in states):
        return "running"
    if any(s == "EXPECTED" for s in states):
        return "waiting"
    if all(s in ("SUCCESS", "NEUTRAL", "SKIPPED") for s in states):
        return "passing"
    return "unknown"


def still_running(rollup: Iterable[GhCheck] | None) -> bool:
    """Whether any check's latest run hasn't finished, whatever the others say.

    That's queued, in progress or waiting: a failure already in doesn't make the rest final.
    """
    return any(
        (c.get("conclusion") or c.get("state") or c.get("status") or "").upper() in PENDING
        for c in keep_latest_runs(rollup)
    )


def list_failed_checks(rollup: Iterable[GhCheck] | None) -> list[CheckFailed]:
    """The checks that failed, by name, with their links: 'circleci: e2e', 'Vercel', 'CI / typecheck'."""
    out: list[CheckFailed] = []
    for c in keep_latest_runs(rollup):
        st = (c.get("conclusion") or c.get("state") or "").upper()
        if st in ("FAILURE", "ERROR", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE"):
            name = c.get("name") or c.get("context") or "a check"
            if name.startswith("continuous-integration/jenkins/"):
                name = f"Jenkins ({name.rsplit('/', 1)[-1]})"  # Jenkins' own status name
            wf = c.get("workflowName")
            out.append(
                {
                    "name": f"{wf} / {name}" if wf and wf != name else name,
                    "url": c.get("detailsUrl") or c.get("targetUrl"),
                }
            )
    return out


def read_job_states(rollup: Iterable[GhCheck] | None) -> dict[str, str]:
    """Return the state of each job a commit's checks report, by the job's name.

    The name is the one GitHub reports it under (a check run's `name`, a status's `context`), and the state its
    ci_state word. A name two workflows share is one job, failing when either fails.
    """
    by = {}  # type: dict[str, list[GhCheck]]
    for c in keep_latest_runs(rollup):
        name = c.get("name") or c.get("context")
        if name:
            by.setdefault(str(name), []).append(c)
    return {n: ci_state(cs) for n, cs in by.items()}


def job_links(rollup: Iterable[GhCheck] | None) -> dict[str, str]:
    """Return the address of each job's page on GitHub, by the job's name.

    It's a check run's detailsUrl or a status's targetUrl, by the name read_job_states reports it under. Only a
    job whose latest runs give one address is there, so a name two workflows share with two pages links to
    neither.
    """
    by = {}  # type: dict[str, set[str]]
    for c in keep_latest_runs(rollup):
        name, url = c.get("name") or c.get("context"), c.get("detailsUrl") or c.get("targetUrl")
        if name:
            by.setdefault(str(name), set()).update([str(url)] if url else [])
    return {n: next(iter(us)) for n, us in by.items() if len(us) == 1}


def pr_heads(home: str) -> Callable[[str], Optional[tuple[str, dict[str, str], dict[str, str]]]]:
    """Return a function that looks up an open PR's latest commit, its jobs and their pages.

    It takes the PR's address and gives its head commit, its jobs (read_job_states) and their pages (job_links),
    from GitHub's last answers as the app keeps them (github.json in the data folder, ghwatch.read_your_prs's:
    nothing is asked anew), read again only when the file changes. Where two answers hold the PR (two checkouts of
    one repo), the one GitHub gave later, which saw its newer head. None for a PR no answer holds open, or whose
    head reports no job.
    """

    def read(url: str) -> Optional[tuple[str, dict[str, str], dict[str, str]]]:
        kept = _open_prs(home)
        pr = kept.get(url) or kept.get(_url_now(home, url))
        head = pr.get("headRefOid") if pr else None
        got = read_job_states(pr.get("statusCheckRollup")) if pr and isinstance(head, str) and head else None
        return (str(head), got, job_links(pr.get("statusCheckRollup") if pr else None)) if got else None

    return read


def _url_now(home: str, url: str) -> str:
    """Return a PR's address under the name its repo has now, as GitHub's answers give it.

    url itself when the repo wasn't renamed."""
    import ghrepo  # lazy: start-up

    names = ghrepo.names_now(home)
    owner, _, rest = url.removeprefix("https://github.com/").partition("/")
    name, _, page = rest.partition("/")
    now = names.get(f"{owner}/{name}".lower())
    return f"https://github.com/{now}/{page}" if now else url


# github.json's open PRs by address, by the file's identity as last read (_open_prs): read once for each state of it
_OPEN: list[tuple[tuple[str, int, int], dict[str, GhPR]]] = []


def _open_prs(home: str) -> dict[str, GhPR]:
    """Return every open PR in GitHub's last answers, by its address.

    Where two answers hold one, it's the one GitHub gave last. They're read from github.json as it is now
    (pr_heads).
    """

    p = os.path.join(home, "github.json")
    try:
        st = own.read_stat(p)
    except OSError:  # none kept yet: no PR read
        return {}
    at = (p, st.st_mtime_ns, st.st_size)
    if _OPEN and _OPEN[0][0] == at:
        return _OPEN[0][1]
    got = {}  # type: dict[str, tuple[float, GhPR]]
    for v in (own.read_dict(p) or {}).values():
        val = v[1] if isinstance(v, list) and len(v) == 2 and isinstance(v[1], dict) else {}
        asked = val.get("asked_at") or 0
        for pr in val.get("open") or [] if isinstance(val.get("open"), list) else []:
            u = pr.get("url") if is_gh_pr(pr) else None
            if isinstance(u, str) and (u not in got or asked > got[u][0]):
                got[u] = (asked, pr)
    _OPEN[:] = [(at, {u: pr for u, (_, pr) in got.items()})]
    return _OPEN[0][1]
