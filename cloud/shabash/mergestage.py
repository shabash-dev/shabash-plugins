"""Decide whether Claude may merge a PR now, from the person's two merge choices and the PR's stage.

The person decides whether Claude may merge PRs into a feature branch as one choice, and feature branches into the
default branch as another; Shabash decides from the stage of the thread and its PR whether this merge may go now.

A chat is one feature branch, its threads the PRs into it (listindex.read_chat_branches). Each `gh pr merge` is one of
these, by the PR's base and head as GitHub has them and the chat branches Shabash keeps, matched by name only as git
names them:

  kind     the PR                                   the person's choice  its stage, before Claude merges it
  thread   into a chat's branch                     merge_feature        the thread's list is finished, and the thread
                                                                         before it merged (after)
  session  a chat's branch into the default branch  merge_main           every thread's list is finished, no PR into
                                                                         the branch is open, and the branch has all of
                                                                         the default's
  main     anything else into the default branch    merge_main           (only its checks, as for every kind)
  other    into any other branch                    merge_feature        none: it goes on

The person picks each choice, Your agent or You, in Setup's Who merges? and on Workflow, and a merge that's
theirs is refused; blocks.agent_merges says whose each is, one nobody picked included. A push that lands the same work
on the same branch is pushgate.py's. The stage is held only where the person added its block for the repo (blocks.py;
none until added): under thread-order, a teammate's approval under teammate-approves; its checks only under
checks-before-merge (mergegate.hold). Where the folder isn't one Shabash knows, nothing is held here. What can't be read (the
PR, the default branch) holds the merge with the reason: a stage not seen isn't a pass. before_tool.held reaches this
through mergegate.hold for a command with `pr merge` in it."""

from __future__ import annotations

import json, os, time
from typing import TYPE_CHECKING, Callable, Mapping

import builton  # the open PRs a follow-up's order reads (LIST_MAX), and what its head is built on
from mergegate import gh_answer  # gh run once within the hook's time
import chat_lines  # the person's words for each hold

if TYPE_CHECKING:
    from records_row import ChatBranch
    from records_carried import ListFile
    from rulebook import Said, Yes  # a refusal and its rule
    from session_types import Event, ChatPlace

# (the person's line, chat_lines', and what Claude is told) for each hold on the person's choices
UNREAD = (
    chat_lines.UNREAD,
    "`gh pr merge` waits until Shabash can see which branch {named} goes into: {why}. Run `gh pr view {named}` and "
    "fix what it says, then try again.",
)
NO_DEFAULT = (
    chat_lines.NO_DEFAULT,
    "Shabash can't tell whether `{base}` is this repo's default branch, so it can't say whether this merge is yours "
    "to make. Ask the person to check the repo's GitHub address in Shabash's Settings, then try again.",
)
REVIEW = (
    chat_lines.YOURS,
    "Merging PRs into {into} is the person's here, so don't {step}: say it's ready for them to review "
    "and merge, and stop there.",
)


def _said(words: tuple[str, str], *facts: tuple[str, str], place: str = "", **v: str) -> tuple[chat_lines.Card, str]:
    """One of the holds above, filled in.

    Its line is a chat_lines card with facts under it and its setting's place."""
    return chat_lines.Card(words[0].format(**v), facts, place), words[1].format(**v)


def gh_read(gh: str, argv: list[str], cwd: str | None, deadline: float) -> tuple[str | None, str]:
    """Read one gh answer within the hook's deadline, or say why it couldn't be read.

    Answers (gh's output, "") or (None, why). Every read shares the hook's one deadline (monotonic seconds): Claude
    Code runs a command whose hook ran out of time, so a read past it holds the merge instead."""
    a = gh_answer(gh, argv, cwd, deadline - time.monotonic())
    if a.failed:
        return None, a.why()
    if a.code:
        return None, a.said() or f"gh ended with {a.code}"
    return a.out, ""


def _chat_branch_held(
    ready: Yes,
    gh: str,
    cwd: str | None,
    home: str,
    deadline: float,
    named: str,
    default: str,
    rec: ChatBranch,
    company: str,
    pr: Mapping[str, object],
) -> tuple[str, Said] | None:
    """Say why a feature branch may not merge into the default branch yet, or None when it may.

    It's a chat's branch, and it may once its threads are ready.
    """
    import chatmerge_gate

    def read(a: list[str]) -> tuple[str | None, str]:
        return gh_read(gh, a, cwd, deadline)

    return _as(ready, chatmerge_gate.held(read, named, rec["branch"], default, rec, company, home, pr, cwd, deadline))


def held(
    args: list[str], gh: str, cwd: str | None, home: str, deadline: float, e: Event | None = None
) -> tuple[str, Said] | None:
    """Say why Claude may not merge the PR the arguments name now, or None when it may.

    Answers (the status line's few words, what Claude is told, with its rule: the person's merge choices or the PR's
    stage, a follow-up's order, a chat's branch ready), else None (also for a folder Shabash doesn't know, and a PR into
    a branch that's neither the default nor a chat's).
    deadline: when every GitHub read must have answered (gh_read). e, the hook's event: a merge into the default branch
    also waits for the person's checks before one (commitchecks.merge_held), read from the chat's transcript.
    Held where the person merges that kind of PR themselves (blocks.agent_merges), and each other hold only where they
    added its block for the repo (blocks.py): a thread's list and order and a chat's branch's threads under
    thread-order, a teammate's approval under teammate-approves, the checks before a merge into the default branch under main-checks; with no
    merge theirs and none of them added, nothing is read (R-merge-choices' control)."""
    import blocks, chat_place, default_branch, ghrepo, listindex, repotop, rulebook, chatmerge_gate  # chat_place: one of the prompt hook's parts

    w = chat_place.repo_at(cwd, home) if cwd else None
    chosen = repotop.choices(w.folder or "") if w else None
    due = rulebook.Due(chosen) if chosen else None
    # on with a merge that's the person's, or any block below: with none of them, nothing is read
    yes = due.rule("R-merge-choices") if due else None
    if not w or not chosen or not due or not yes:
        return None
    p = w.project
    order, ready, person = due.rule("R-merge-order"), due.rule("R-chat-branch-ready"), due.rule("R-merge-person")
    named = " ".join(args) or "this branch's PR"
    # the PR and the repo's open PRs (after's, for a thread's PR) at once, so the hook waits one answer for them, not
    # two: the open PRs are read for every merge here, as whether they're needed comes from the PR's own answer
    answers = chatmerge_gate.at_once(
        lambda a: gh_read(gh, a, cwd, deadline),
        {"pr": ["pr", "view", *args, "--json", PR_VIEW], "open": OPEN_PRS},
    )
    out, why = answers["pr"]
    try:
        pr = json.loads(out or "")  # nothing read: as unreadable as an answer that isn't JSON
        base, head = pr["baseRefName"], pr["headRefName"]
    except (ValueError, KeyError, TypeError):
        return _as(yes, _said(UNREAD, named=named, why=why or "gh gave no answer"))
    # the default branch as git has it now, by the remotes that fetch the PR's repo, else the last build's
    local = chatmerge_gate.Local(w.folder or cwd, deadline, "chat-tracking")  # a git that can't say: the build's
    remotes = default_branch.fetching(ghrepo.parse_github(str(pr.get("url") or "")), local.git)
    names = default_branch.default_now(p, remotes, local.git)
    default = base if base in names else min(names, default=None)  # a name that isn't the base: the PR goes elsewhere
    chats = listindex.read_chat_branches(p["key"])
    k = chatmerge_gate.classify_merge(base, head, default, {r["branch"] for r in chats.values()})
    if k == "unknown":
        return _as(yes, _said(NO_DEFAULT, (chat_lines.NEXT, chat_lines.NO_DEFAULT_NEXT), base=base))
    into_main = k in ("session", "main")
    if not blocks.agent_merges(chosen, into_main=into_main):
        return _as(
            yes,
            _said(
                REVIEW,
                (chat_lines.NEXT, chat_lines.YOURS_NEXT),
                (chat_lines.LINK, str(pr.get("url") or "")),
                place="pick:merge_main" if into_main else "pick:merge_feature",
                head=head,
                base=base,
                into=f"`{base}`",
                step=f"merge {named}",
            ),
        )
    if k == "other" or k == "thread" and not order:
        return None
    if k == "thread":
        return _thread_held(yes, order, gh, cwd, home, deadline, p["key"], named, pr, answers["open"])
    if k == "session" and ready:
        rec = next(r for r in chats.values() if r["branch"] == head)
        not_ready = _chat_branch_held(ready, gh, cwd, home, deadline, named, str(default), rec, p["key"], pr)
        if not_ready:
            return not_ready
    waits = _as(person, _person(w, pr, named, base, lambda a: gh_read(gh, a, cwd, deadline))) if person else None
    main = due.rule("R-main-checks")
    return waits or (_checks_first(main, e, cwd, named, default or "", head) if main else None)


def _thread_held(
    yes: Yes,
    order: Yes | None,
    gh: str,
    cwd: str | None,
    home: str,
    deadline: float,
    key: str,
    named: str,
    pr: Mapping[str, object],
    listed: tuple[str | None, str],
) -> tuple[str, Said] | None:
    """Hold a thread's PR into its chat's branch until its list is done and the thread before it merged.

    The thread is the one the PR's own stamp or ID line names, by its own events, never its branch's link. listed:
    gh's answer for the repo's open PRs, which after reads."""
    import chat_marks, listprogress, listread, prmarks  # chat_marks: one of the prompt hook's parts

    tid = chat_marks.thread_of(prmarks.of_pr(key, pr, home))
    c = listread.by_id(tid) if tid else None
    if not listprogress.is_work_finished(c):
        import fixcheck

        said = fixcheck.still_open(c)
        return _as(
            yes,
            (
                "its thread's list isn't finished" if tid else "Shabash has no thread for it",
                f"{named} is a thread's PR, and Claude merges it into the chat's branch once every step of its "
                f"to-do list{' and doc' if c else ''} is ticked"
                + (
                    "." + (" " + said if said else "")
                    if tid
                    else ": Shabash has no thread for this PR, so it's the person's to merge."
                ),
            ),
        )
    return _as(order, after(gh, cwd, deadline, key, home, named, tid, c, pr, listed))


# what the one read of the PR asks: its branches, head and description, and for a PR into the default branch GitHub's
# reviewDecision, the files it lists and how many it changes (_person). gh asks GitHub for `files(first: 100)` (the
# query in gh's own binary, as `strings $(command -v gh)` shows), so changedFiles tells a cut list
PR_VIEW = "number,url,author,baseRefName,headRefName,headRefOid,body,reviewDecision,files,changedFiles"


def _person(
    w: ChatPlace, pr: Mapping[str, object], named: str, base: str, read: Callable[[list[str]], tuple[str | None, str]]
) -> tuple[str, str] | None:
    """Say why a PR into the default branch waits for a person, with who gets each wait past.

    The waits are gates.person_waits' (docs/SETTINGS.md §4.6), each with gates.PAST: where the person added the
    teammate-approves block for the repo (held), a team's or their own. A thread PR in it that went over the size never
    makes it wait: the size is no hard stop on merging. A reviewDecision gh didn't give holds a team's repo (gates.WAITS "unread"); an own repo goes on
    by its checks. In a team's repo it also waits until a teammate approves its head commit (gates.is_head_approved), its
    reviews read through read (gh_read) only where GitHub's own decision doesn't already ask for a person."""
    import choices, gates

    p, root = w.project, w.folder
    team = choices.kind_of(p) is True
    decision = pr.get("reviewDecision")
    if not isinstance(decision, str) and team:
        return gates.WAITS["unread"], (
            f"{named} goes into `{base}` in a team's repo, which waits for a person when GitHub requires a review, and "
            f"GitHub's answer for it had no review decision: {gates.PAST['unread']}."
        )
    files, changed = pr.get("files"), pr.get("changedFiles")
    paths = [str(f.get("path") or "") for f in files if isinstance(f, dict)] if isinstance(files, list) else []
    waits = gates.person_waits(
        decision if isinstance(decision, str) else "",
        paths,
        gates.repo_rules(root),
        os.path.basename(root),
        changed if isinstance(changed, int) else None,
    )
    if team and not any(k in ("review", "changes") for k, _ in waits):
        waits += _approval(pr, read)
    if not waits:
        return None
    ways = "; ".join(f"{phrase}: {gates.PAST[key]}" for key, phrase in waits)
    whose = "a teammate's" if team else "your"
    return " · ".join(phrase for _, phrase in waits), (
        f"{named} goes into `{base}`, and it waits for a person. {ways}. Don't merge it: tell the person \"it's ready "
        f'for {whose} review" and why, and stop there.'
    )


def _approval(pr: Mapping[str, object], read: Callable[[list[str]], tuple[str | None, str]]) -> list[tuple[str, str]]:
    """Find the wait that holds a team's PR into the default branch until a teammate approves it.

    Answers [] when it has such an approval, else the one wait that holds it: no such approval, or GitHub's reviews
    not read (with why). The reviews are the PR's own repo's,
    from its url, every page of them."""
    import gates

    author = pr.get("author")
    login = str(author.get("login") or "") if isinstance(author, dict) else ""
    argv = gates.reviews_argv(str(pr.get("url") or ""))
    out, why = read(argv) if argv else (None, "gh gave no PR address")
    reviews = gates.reviews_of(out) if out is not None else None
    if reviews is None:
        said = why or "an answer that isn't JSON"
        return [("reviews", f"{gates.WAITS['reviews']} ({said})")]
    if gates.is_head_approved(reviews, login, str(pr.get("headRefOid") or "")):
        return []
    # no one but its author can approve it on GitHub: an approval that can never come isn't waited for, and the merge
    # goes on by its checks, as in the person's own repo. A list not read keeps the wait
    who = gates.approvers_argv(str(pr.get("url") or ""))
    can, _ = read(who) if who and login else (None, "")
    if can is not None and not gates.others_can_approve(can, login):
        return []
    return [("approval", gates.WAITS["approval"])]


def _checks_first(
    yes: Yes, e: Event | None, cwd: str | None, named: str, default: str, head: str
) -> tuple[str, Said] | None:
    """Hold a merge into the default branch while the chat hasn't passed the person's checks before one.

    Asked of a merge every other hold let through, since its last change there (commitchecks.merge_held). Last, so the
    suite is never run for a merge the person's Settings keep, or one whose chat's branch isn't ready. head, the PR's
    branch, says which work copy's edits and pushes are this PR's."""
    if e is None:
        return None
    import commitchecks

    not_passed = commitchecks.merge_held(yes, e, cwd, named, default, head)
    return ("the checks before a merge into the default branch haven't passed", not_passed) if not_passed else None


def _as(yes: Yes | None, got: tuple[str, str] | None) -> tuple[str, Said] | None:
    """Give a hold's status line and words, said for the rule that's on; None with either missing."""
    return (got[0], yes.refuse(got[1])) if yes and got else None


class GitSilent(Exception):
    """git didn't answer within the hook's time: whether the branch is built on a PR can't be told."""


def _is_ancestor(cwd: str | None, a: object, b: object, deadline: float) -> bool:
    """Tell whether commit a is in commit b's history here, as git merge-base --is-ancestor answers.

    False for a commit this checkout doesn't have, which a branch made here can't hold. GitSilent when git doesn't
    answer in the hook's time."""
    import subprocess, programpaths, programruns

    if not (isinstance(a, str) and a and isinstance(b, str) and b):
        return False
    left = deadline - time.monotonic()
    if left <= 0:
        raise GitSilent()
    try:
        argv = [programpaths.require_program("git"), "-C", cwd or ".", "merge-base", "--is-ancestor", a, b]
        r = programruns.run_captured(argv, "chat-tracking", timeout=min(2.0, left))
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GitSilent() from e
    return r.returncode == 0  # 1: not in its history; 128: a commit this checkout doesn't have


def after(
    gh: str,
    cwd: str | None,
    deadline: float,
    key: str,
    home: str,
    named: str,
    tid: str | None,
    c: ListFile | None,
    pr: Mapping[str, object],
    listed: tuple[str | None, str],
) -> tuple[str, str] | None:
    """Say why a finished thread's PR waits for the thread before it, or None when it doesn't.

    Claude's own merges keep the order the app's Merge keeps (review.waits_on). The thread before is the one its list
    follows up on (`Carries on:`), else the one
    whose open PR its head holds (builton.find_pr_below, as the app asks when it opens a PR, and written to its list the same
    way). It goes through once that thread's PR merged on GitHub, its list is put away as done, the person closed it,
    or it has no PR open and none stamped for it (prmarks.of_thread). What can't be read holds it with the reason. GitHub is
    asked only what the answer depends on: the repo's open PRs, and only when the thread before has none open but one
    recorded, its own PRs by its ID (merged_of), so the reads fit the hook's time however many PRs the repo has had
    (reading the newest few hundred with their descriptions would take most of it). listed: gh's answer for the repo's open PRs
    (OPEN_PRS), read beside the PR's own (held)."""
    import listheader, prmarks, threadfiles

    out, why = listed
    try:
        prs = [x for x in json.loads(out or "") if isinstance(x, dict)]
    except (ValueError, TypeError):  # nothing read: as unreadable as an answer that isn't JSON
        prs = None
    if prs is None:
        return (
            "Shabash couldn't read this repo's PRs",
            f"`gh pr merge` waits until Shabash can see whether {named} merges after another thread's PR: "
            f"{why or 'gh gave no answer'}. Run `gh pr list` and fix what it says, then try again.",
        )
    live = [x for x in prs if x.get("state") == "OPEN"]
    of = {x.get("number"): prmarks.of_pr(key, x, home) for x in live}
    try:
        problem, under = _built_on(cwd, deadline, pr, live, of, tid)
    except GitSilent:
        return (
            "git didn't answer in time",
            f"`gh pr merge` waits until Shabash can see with git whether {named} is built on another thread's open "
            "PR, and git didn't answer in time. Try again.",
        )
    if problem:
        return ("it's built on two PRs at once", f"Don't merge {named} yet. {problem}.")
    before = (c.get("follows") if c else None) or (of.get(under.get("number")) if under else None)
    if not before:
        return None
    # built on its open PR: it merges after it, as the app writes it (review.one_pr); a typed thread's as a line of
    # its record, which writes its list (threadfiles.save_head_change)
    if c and under and not c.get("follows") and not threadfiles.save_head_change(home, c["path"], follows=before):
        listheader.set_follows(c, before)
    return _before_merged(gh, cwd, deadline, key, home, named, before, live, of)


def _built_on(
    cwd: str | None,
    deadline: float,
    pr: Mapping[str, object],
    live: list[dict[str, object]],
    of: dict[object, str | None],
    tid: str | None,
) -> tuple[str | None, dict[str, object] | None]:
    """Find which open PR this PR's head is built on, or why the order can't be told.

    GitSilent when git doesn't answer in the hook's time."""
    head = pr.get("headRefOid")
    kept: dict[str, dict[str, str]] = {}  # this branch's rebased copies, read once one is needed

    def holds(h: object) -> bool:
        """Tell whether this branch holds commit h, in its history or replayed into it by its own rebase.

        A rebase onto main puts the parent's commits under new IDs (rewrites.copy_on)."""
        import rewrites

        if _is_ancestor(cwd, h, head, deadline):
            return True
        try:
            # this Mac's branch at the PR's head, whatever name it was pushed under, else GitHub's name for it
            here = rewrites.branches_at(cwd or ".", head, deadline) or [str(pr.get("headRefName") or "")]
            copy = rewrites.copy_on(cwd or ".", here, h, kept, deadline)
        except rewrites.Unanswered:
            raise GitSilent() from None  # can't be told: held, as the ancestor check holds it
        return bool(copy) and _is_ancestor(cwd, copy, head, deadline)

    return builton.find_pr_below(
        live,
        lambda x: of.get(x.get("number")),
        tid,
        holds,
        lambda a, b: _is_ancestor(cwd, a, b, deadline),
    )


def _before_merged(
    gh: str,
    cwd: str | None,
    deadline: float,
    key: str,
    home: str,
    named: str,
    before: str,
    live: list[dict[str, object]],
    of: dict[object, str | None],
) -> tuple[str, str] | None:
    """Hold a follow-up's PR while the thread before it has a PR that hasn't merged, or say None.

    The thread before goes through with no list, its list put away as done, or closed by the person."""
    import base, listread, prmarks, chatmerge_gate

    b = listread.by_id(before)
    # no list, put away as done, or closed by the person (its row dropped, its list left in place): nothing to wait
    # for, as review.waits_on reads it, so a closed thread with no PR (its work all in ignored files) never holds one
    if b is None or b.get("archived") or chatmerge_gate.is_thread_closed(home, before):
        return None
    name = base.make_plain_line(b.get("title") or before)
    nums = ", ".join(f"#{x['number']}" for x in live if of.get(x.get("number")) == before)
    if nums:
        return (
            f"it merges after {nums}",
            f"{named} is a follow-up to {name} ({nums}), whose PR hasn't merged yet, so it merges after it: merge "
            f"{nums} first, then this one.",
        )
    # no PR of its own open, and none stamped for it (prmarks.of_thread: each PR opened, by Claude, by the app's Open PR
    # or filed later): nothing of its to merge first, so GitHub isn't asked. Its commits, if this PR is built on them,
    # come in with it; the chat's branch still goes into the default branch only once every thread is finished
    # (chatmerge_gate.held)
    stamped = prmarks.of_thread(key, before, home)
    if not stamped:
        return None
    opened = stamped[-1]
    merged, why = merged_of(gh, cwd, deadline, key, home, before)
    if merged:
        return None
    if merged is None:
        return (
            "Shabash couldn't read whether the thread before merged",
            f"`gh pr merge` waits until Shabash can see whether {name}'s PR merged, as {named} merges after it: {why}. "
            "Run `gh pr list --state merged` and fix what it says, then try again.",
        )
    return (
        f"it merges after #{opened}",
        f"{named} is a follow-up to {name}, whose PR #{opened} hasn't merged yet, so it merges after it: merge #{opened} "
        "first, then this one. If it won't merge, the person closes its thread in Shabash.",
    )


PR_FIELDS = "number,state,headRefOid,body"  # what after reads of a PR: its thread (prmarks.of_pr) and its head
OPEN_PRS = ["pr", "list", "--state", "open", "--limit", str(builton.LIST_MAX), "--json", PR_FIELDS]  # after's read


def merged_of(gh: str, cwd: str | None, deadline: float, key: str, home: str, tid: str) -> tuple[bool | None, str]:
    """Tell whether a thread has a merged PR, asking GitHub only for its own PRs.

    Answers (whether thread tid has a merged PR, "") or (None, why it couldn't be read). Each PR stamped for it is read
    by number (prmarks.of_thread), then, for an older PR with no stamp that only its description names, GitHub's search for its ID and any it had before (threadid.old_ids); a hit counts only once
    its stamp or ID line names tid."""
    import prmarks, threadid

    for n in prmarks.of_thread(key, tid, home):
        out, why = gh_read(gh, ["pr", "view", str(n), "--json", PR_FIELDS], cwd, deadline)
        try:
            x = json.loads(out or "")
        except ValueError:
            x = None
        if not isinstance(x, dict):
            return None, why or "gh gave no answer"
        if x.get("state") == "MERGED" and prmarks.of_pr(key, x, home) == tid:
            return True, ""
    out, why = gh_read(
        gh,
        ["pr", "list", "--state", "merged", "--search", " OR ".join(f'"{i}"' for i in [tid, *threadid.old_ids(tid)]) + " in:body", "--limit", str(builton.LIST_MAX),
         "--json", PR_FIELDS],
        cwd, deadline,
    )  # fmt: skip
    try:
        hits = json.loads(out or "")
    except ValueError:
        hits = None
    if not isinstance(hits, list):
        return None, why or "gh gave no answer"
    return any(isinstance(x, dict) and prmarks.of_pr(key, x, home) == tid for x in hits), ""
