"""Find which other task's open pull request a branch is built on.

It's the one the branch's commits hold, by the PR's head commit as GitHub has it, never by names or by when either
opened.

One thread is one PR into its chat's branch (D80, D91), so a thread whose branch merged another thread's branch in
merges after that one, and Claude's own merges keep that order too.

The hook before a tool runs asks when Claude merges one (plugin/hooks/mergestage.py). Standalone (the standard library only), so the hooks carry a copy
(plugin/hooks/builton.py, made by mac/build.sh).
"""

from __future__ import annotations

from typing import Callable, Mapping, Sequence, TypeVar

import kinds

P = TypeVar("P", bound=Mapping[str, object])  # a PR as its caller reads it, given back the same

LIST_MAX = 300  # the repo's newest PRs read for it: a thread's PR is never older than that in practice


def find_pr_below(
    prs: Sequence[P],
    thread_of: Callable[[P], str | None],
    tid: str | None,
    holds: Callable[[object], bool],
    is_ancestor: Callable[[object, object], bool],
) -> tuple[str | None, P | None]:
    """Find the open PR just below this branch, or say why the order can't be told.

    It gives (why the order can't be told, or None; the open PR just below this branch, or None).

    Prs: the repo's PRs as gh lists them (number, state, headRefOid); thread_of(pr): each one's thread, by its number;
    tid: this branch's thread, whose own PRs never count; holds(head): whether this branch holds that commit;
    is_ancestor(a, b): whether commit a is in b's history. The PR built on all the others it holds is the one just
    below, and merges right before it; two it holds that aren't one after another (it merged both in) can't be put in
    one order.
    """
    under = [
        x
        for x in prs
        if kinds.gh_pr_state(x) == "OPEN" and thread_of(x) not in (None, tid) and holds(x.get("headRefOid"))
    ]
    top = [x for x in under if all(y is x or is_ancestor(y.get("headRefOid"), x.get("headRefOid")) for y in under)]
    if under and not top:
        nums = ", ".join(f"#{x['number']}" for x in under)
        return f"This branch is built on {nums}, which aren't one after another: merge one into the other first", None
    return None, top[0] if top else None
