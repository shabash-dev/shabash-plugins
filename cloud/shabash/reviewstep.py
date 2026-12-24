"""Say how the agent reviews a branch before its PR merges.

The words are shared by /pr, /merge and mergegate. Hook-only, like thread_cmd.py, whose steps take these words; the review itself is the reviewer agent's.
"""

from __future__ import annotations

import os
from base import tests_way  # how Claude is told to run tests: the guide's testing page
import own, standards

REVIEW = "{review}"  # where a step's words take the review, with the PR review chosen (review_step)
BASE = "{base}"  # where /pr's step says the branch its PR goes into: the chat's own branch, when the thread has one
REVIEWER = "shabash-pr-reviewer"  # the agent Setup writes into Claude Code's agents folder (hooks_own_agents.REVIEWER)


def review_run(lst: str | None = None) -> str:
    """Say how the agent runs the review before a PR merges, and what the reviewer reads.

    It's said once for /pr, /merge and mergegate's refusal: the reviewer agent, the review page it reads, the
    guide's first page (which wins where it disagrees: E37), the thread's spec and plan and the person's
    messages (asks.py, written by the hook before this) when its list (lst) is known, and the sections of its
    repo's docs the plan read, ticked for PR (docs_read), so it checks the work is what was asked, and its `##
    Review` part in the PR's description.
    """
    import listindex, threaddocs  # lazy: start-up

    first = standards.write_guide(listindex.ROOT)
    page = standards.shorten_shown_path(os.path.join(os.path.dirname(first), "review.md"))
    import asks  # lazy: start-up

    doc = (
        f", the thread's spec `{standards.shorten_shown_path(threaddocs.doc_path(lst))}` and plan "
        f"`{standards.shorten_shown_path(threaddocs.plan_path(lst))}`, and what the person asked in its chats "
        f"`{standards.shorten_shown_path(asks.name_asks_file(lst))}`"
        if lst
        else ""
    )
    read = docs_read(lst, "pr")
    if read:  # the repo's own docs the plan read, ticked for PR: the branch checked against their words (cited_docs)
        doc += f", and the sections of this repo's docs its plan read, to check the branch against their words: {read}"
    return (
        f"start the `{REVIEWER}` agent (the Agent tool, subagent_type `{REVIEWER}`), telling it the branch, the "
        f"default branch, the review page `{page}`, the guide's first page "
        f"`{standards.shorten_shown_path(first)}`{doc}, and wait "
        f"for it. It commits its own fixes: after it, run the tests and "
        f"lint again {tests_way()}. Put the `## Review` part it returns in the PR's description as it returned it, in place "
        "of any older one"
    )


def review_short(lst: str | None) -> str:
    """Say in few words how the agent runs the review, for a PR whose description Shabash wrote.

    It's /pr's review for a recorded thread (the facts' `written`): the reviewer by name with what it reads,
    since its own file says what it does with them, runs the tests after each fix and returns the `## Review`
    part, which prbody.write_pr_prompt's words put in that description. Of the thread's files: its list, which
    is its product spec, an older thread's spec file where it still has one, its plan and its asks.
    """
    import asks, listindex, threaddocs  # lazy: start-up

    first = standards.write_guide(listindex.ROOT)
    files = [os.path.join(os.path.dirname(first), "review.md"), first]
    spec = [threaddocs.doc_path(lst)] if lst and own.is_path_there(threaddocs.doc_path(lst)) else []
    files += [lst, *spec, threaddocs.plan_path(lst), asks.name_asks_file(lst)] if lst else []
    read = docs_read(lst, "pr")
    return (
        f" Before the push, start the `{REVIEWER}` agent with the branch, the default branch and "
        + ", ".join(f"`{standards.shorten_shown_path(x)}`" for x in files)
        + (f", and these sections of this repo's docs: {read}" if read else "")
        + ", and wait for it."
    )


def docs_read(lst: str | None, step: str) -> str:
    """Name the sections of the repo's docs the task's plan read for a step, or "" with none.

    They're the ones ticked for step, as a note names them (docsread.read_for).
    """
    if not lst:
        return ""
    import docsread  # lazy: start-up

    return docsread.name_sections(docsread.read_for(lst, step))


def runs_review(agent: str) -> bool:
    """Whether this agent runs Shabash's PR reviewer, so its PRs are held for the review.

    It's R-pr-review's agents (rulebook: those whose profile hears its review moment, hook_fallback["reviewer"]).
    Setup writes the reviewer into Claude Code's agents folder only (hooks_own_agents.own_agent_file), so an agent that
    can't start it is never held for a part it can't write.
    """
    import rulebook  # lazy: start-up

    return agent in rulebook.BY_ID["R-pr-review"].agents


def review_step(name: str, agent: str = "claude", lst: str | None = None, held: bool = False) -> str:
    """Return the review step in /pr's and /merge's steps when the person added the review-first block.

    held is that block for the thread's repo, which prompt_note reads as the hold does, by R-pr-review's yes in the
    chat's folder. A fresh agent cleans the branch to the team's guidelines and the review page, and the PR's
    description carries what it did. mergegate holds `gh pr ready` and `gh pr merge` while that part is missing under
    that same block, so a draft PR opened by Done is reviewed too. Only an agent that runs the reviewer is given the
    step (runs_review), as only its merge is held for it.
    """
    if name not in ("pr", "merge") or not runs_review(agent) or not held:
        return ""
    if name == "pr":
        return f" Before the push, review the branch: {review_run(lst)}."
    return f" With a PR whose description has no `## Review` part, {review_run(lst)}, before anything below."
