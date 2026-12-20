"""Which repo a folder belongs to, and the person's own choices for that repo.

It's for a folder Claude works in, asked by the hook before a tool runs (before_tool.py) and the checks before a
commit (commitchecks.py): the repo's top folder, and the choices (repochoices.py), kept under its main checkout
whichever checkout of it Claude is in.

Nothing is looked at in a folder the person didn't tick, but for a work copy of a repo they did, which that repo's
blocks hold wherever it is (whose_chat.takes).
"""

from __future__ import annotations


import flags, gitplace, programpaths, repochoices, rulebook, whose_chat  # the hooks' shared modules, most of them copies of the engine's

WHY = "before_tool"  # what each look here is recorded under (reads.REASONS)

_TOP: dict[str, str] = {}


def toplevel(d: str) -> str:
    """Return the top folder of the repo a folder is in, or nothing when it isn't one the person chose.

    It's as git names it (symlinks resolved), and "" for a folder that isn't a ticked repo's (whose_chat.takes) or one
    in no repo. It's found by looking for .git up the tree (gitplace), and git asked only when that doesn't settle it.
    """
    if not whose_chat.takes(d or ".", WHY):
        return ""  # no ticked repo's: nothing in it is looked at
    if d not in _TOP:
        place = gitplace.find_checkout(d or ".", WHY)
        _TOP[d] = place.top if place else _git_top(d)
    return _TOP[d]


def _git_top(d: str) -> str:
    r = programpaths.ask_git(d or ".", "rev-parse", "--show-toplevel", why=WHY, timeout=1.5)
    # git missing or slow (None): no answer, as for an unticked folder
    return r.stdout.strip() if r is not None and r.returncode == 0 else ""


def choices(cwd: str) -> repochoices.Choices:
    """Return the person's own choices for the repo a folder is in, from any checkout of it.

    They're read (repochoices.py) whichever checkout of it Claude is working in: kept under its main checkout, where
    Settings saves them; for a ticked folder in no checkout, under it or a folder above, and for a work copy git can't
    place, under its repo. A folder the person didn't tick has none, whatever was saved while it was ticked; with a
    settings file that doesn't read, nobody can say it isn't ticked, so what was saved still holds.
    """
    if not cwd:
        return repochoices.get_choices("")  # no folder named: the defaults
    top = toplevel(cwd)
    if not top:
        if flags.is_folder_ticked(cwd, WHY) or flags.settings_broken():
            return repochoices.find_nearest_choices(cwd)
        return repochoices.get_choices(whose_chat.copy_of(cwd) or "")
    return repochoices.get_choices(gitplace.main_checkout(top, WHY, lambda d: flags.is_folder_ticked(d, WHY)))


def due(*folders: object) -> rulebook.Due:
    """Return what the rulebook holds to in the repos these folders are in.

    It's the rulebook's Due, by each repo's choices (choices: the main checkout's choices, whichever checkout each
    is), as the hooks ask; a folder in no repo the person ticked has no block.
    """
    return rulebook.Due(*(choices(str(f or "")) for f in folders))
