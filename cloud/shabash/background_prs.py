"""Tie a PR opened by a background command to its task, at the end of the turn that heard it finish.

A PR is tied as it opens, by the link gh prints (commit_stamps.stamp_pr). A command sent to the background hasn't
printed it when its hook runs, and no hook runs when it ends: Claude Code hands Claude a notice instead, as a turn of
its own or slipped into a running one, and both end with a Stop. So at each Stop, each notice of that turn saying a
command finished with exit code 0 is matched to its command in the transcript by the tool-use ID it carries, and when
that command opened one PR, its link is read from GitHub by the branch it was opened from: its --head, else the branch
Claude Code wrote beside the call. The link is then stamped as if gh had printed it, so the stamp is the same.
"""

from __future__ import annotations
import json, os, re, time
import agentio, asks, base, bgjobs, flags, reads, tool_call, turns

TYPE_CHECKING = False  # true only for a type checker
if TYPE_CHECKING:
    from collections.abc import Iterable
    from session_types import Event

WHY = "chat-tracking"  # the transcript, read as the other hooks read it
NOTICE_CALL = re.compile(r"<tool-use-id>([^<]+)</tool-use-id>")
NOTICE_SUMMARY = re.compile(r"<summary>(.*?)</summary>", re.S)
EXIT_0 = re.compile(r"\(exit code 0\)\s*$")  # how a notice's summary ends for a command that succeeded


def finished_calls(notices: str) -> dict[str, str]:
    """Return each command the notices say finished with exit code 0, by tool-use ID, with its job ID.

    Only a "completed" notice whose summary ends "(exit code 0)" counts: Claude Code says completed for any exit."""
    out: dict[str, str] = {}
    for block in bgjobs.NOTICE_RE.findall(notices):
        call, job = NOTICE_CALL.search(block), bgjobs.NOTICE_ID.search(block)
        status, summary = bgjobs.NOTICE_STATUS.search(block), NOTICE_SUMMARY.search(block)
        if call and job and status and summary and status.group(1).strip() == "completed":
            if EXIT_0.search(summary.group(1)):
                out[call.group(1).strip()] = job.group(1).strip()
    return out


def turn_notices(back: Iterable[bytes]) -> str:
    """Return the notices handed to Claude in the turn that just ended.

    They're read from the transcript's lines, given last first. Lines are taken back to the turn's start: the prompt it began with, which Claude Code marks with its origin (the
    person, another session, a notice), or one the person typed where it marks none. A notice only queued isn't
    counted: it's counted in the turn it's handed over in, so each is counted once."""
    found: list[str] = []
    for d in bgjobs.read_json_records(back):
        if d.get("isSidechain") or d.get("type") == bgjobs.QUEUED_NOTICE[0]:
            continue
        found.append(bgjobs.read_task_notices(d))
        if d.get("type") == "user" and (d.get("origin") is not None or asks.from_person(d)):
            break
    return "\n".join(found)


def find_call(path: str, call: str, job: str) -> tuple[str, str, str] | None:
    """Return a background Bash call's command, folder and branch, found in the transcript by its ID.

    Only a call whose result Claude Code marked as sent to the background as that job (backgroundTaskId) counts, so
    an ID only quoted somewhere names nothing. None when the transcript holds no such call."""
    found: tuple[str, str, str] | None = None
    sent = False
    with reads.open_text(path, WHY, errors="ignore") as fh:
        for d in base.json_records(line for line in fh if call in line):
            for b in base.ensure_list(base.find_value_at(d, "message", "content")):
                if not isinstance(b, dict):
                    continue
                inp = b.get("input")
                if b.get("type") == "tool_use" and b.get("id") == call and isinstance(inp, dict):
                    cmd = inp.get("command")
                    if b.get("name") == "Bash" and isinstance(cmd, str):
                        found = (cmd, str(d.get("cwd") or ""), str(d.get("gitBranch") or ""))
                if b.get("type") == "tool_result" and b.get("tool_use_id") == call:
                    r = d.get("toolUseResult")
                    sent = sent or (isinstance(r, dict) and r.get("backgroundTaskId") == job)
    return found if sent else None


def pr_link(head: str, repo: str | None, folder: str, deadline: float) -> str | None:
    """Return the link of the PR GitHub has from a branch, read with the person's own gh, or None.

    None with GitHub off, which is the person's choice, and when GitHub doesn't say by deadline (kept in the hook's
    trace, as commit_stamps.pr_head keeps it)."""
    import mergegate, mergestage

    home = flags.find_data_home()
    if not mergegate.asks_github(home):
        return None
    gh = mergegate.gh_path(home)
    if not gh:
        out, why = None, "gh isn't saved in Setup"
    else:
        argv = ["pr", "view", head, "--json", "url", *(["--repo", repo] if repo else [])]
        out, why = mergestage.gh_read(gh, argv, folder, deadline)
    try:
        pr = json.loads(out or "")
    except ValueError:  # nothing read, or not GitHub's JSON: as unread
        pr, why = None, why or "gh's answer wasn't JSON"
    url = pr.get("url") if isinstance(pr, dict) else None
    if not isinstance(url, str) or not tool_call.PR_URL.fullmatch(url):
        agentio.trace(f"background pr unread for {head}: {why or 'no link in the answer'}")
        return None
    return url


def stamp_background_prs(home: str, sid: str, e: Event) -> list[str]:
    """Stamp the PR each command this turn heard finish opened, and return their links.

    A command that opened several PRs, or none, is left: GitHub can't pair several links with their creates by one
    branch, and the app ties a PR it lists by its branch (review.stamp_by_branch)."""
    import commit_stamps
    from mergegate import GH_SECONDS  # the hooks' one wait on GitHub

    path = turns.own_transcript(e)
    if not sid or not path:
        return []
    try:
        calls = finished_calls(turn_notices(turns.lines_back(reads.at(os.path.dirname(path), WHY), path)))
        found = {call: find_call(path, call, job) for call, job in calls.items()}
    except OSError:  # the transcript went or can't be read: nothing to tie
        return []
    deadline = time.monotonic() + GH_SECONDS
    done: list[str] = []
    for got in found.values():
        if not got:
            continue
        cmd, cwd, branch = got
        ran: Event = {**e, "tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": cwd}
        creates = tool_call.opened_prs(ran)
        if len(creates) != 1:
            continue
        words, folder = creates[0]
        head = tool_call.create_flag(words, tool_call.HEAD) or branch
        if not head or tool_call.expanded(head):
            continue
        url = pr_link(head, tool_call.create_flag(words, tool_call.REPO), folder or cwd, deadline)
        stamps = commit_stamps.stamp_pr(home, sid, {**ran, "tool_response": {"stdout": url}}, head) if url else None
        done += [str(s["url"]) for s in stamps or []]
    return done
