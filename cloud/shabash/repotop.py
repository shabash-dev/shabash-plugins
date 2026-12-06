"""Which repo a folder Claude works in belongs to, for the hook before a tool runs (before_tool.py) and the checks
before a commit (commitchecks.py): its top folder, and the person's own choices for it (repochoices.py), kept under
its main checkout whichever checkout of it Claude is in. Nothing is looked at in a folder the person didn't tick."""

from __future__ import annotations


import flags, gitplace, repochoices  # the hooks' shared modules, most of them copies of the engine's

WHY = "before_tool"  # what each look here is recorded under (reads.REASONS)

_TOP: dict[str, str] = {}


def toplevel(d: str) -> str:
    """The repo folder d is in, as git names it (symlinks resolved), or "" for a folder the person didn't tick or one in
    no repo: found by looking for .git up the tree (gitplace), and git asked only when that doesn't settle it."""
    if not flags.ticked(d or ".", WHY):
        return ""  # a folder the person didn't tick: nothing in it is looked at
    if d not in _TOP:
        place = gitplace.find(d or ".", WHY)
        _TOP[d] = place[0] if place else _git_top(d)
    return _TOP[d]


def _git_top(d: str) -> str:
    r = flags.ask_git(d or ".", "rev-parse", "--show-toplevel", why=WHY, timeout=1.5)
    # git missing or slow (None): no answer, as for an unticked folder
    return r.stdout.strip() if r is not None and r.returncode == 0 else ""


def choices(cwd: str) -> repochoices.Choices:
    """The person's own choices for the repo cwd is in (repochoices.py), whichever checkout of it Claude is working in:
    kept under its main checkout, where Settings saves them; for a folder in no checkout, under it or a folder above."""
    if not cwd:
        return repochoices.get("")  # no folder named: the defaults
    top = toplevel(cwd)
    if not top:
        return repochoices.near(cwd)
    return repochoices.get(gitplace.main_checkout(top, WHY, lambda d: flags.ticked(d, WHY)))
