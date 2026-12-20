"""List every git and gh subcommand Shabash runs, and say how the read record names a program run.

They're the closed lists Setup's Folders and GitHub steps show before you allow them, which say exactly what
Shabash searches for and reads (trust rule 7), and the one rule that turns a command into the words the
record keeps ("git status", "gh pr list"), never anything the person's text could be in. reads.record_run
names each run here and fails the suite on a git or gh subcommand not in RUNS; tools/runs_check.py checks
the list against the code both ways. Plain Python with no imports of Shabash's, as reads.py is: mac/build.sh
copies both beside the hooks and the receipt.
"""

from __future__ import annotations

import os, re

# every subcommand of git and gh Shabash runs, as program_of names it: what Setup's Folders and GitHub steps list
# before you allow them. Running one that isn't here fails the suite (reads.record_run), and one here that no code runs
# fails lint (tools/runs_check.py), so a change that runs a new one adds it here, and Setup says it.
RUNS = {
    "git": (
        "branch",
        "check-ref-format",
        "config",
        "describe",
        "diff",
        "diff-tree",
        "fetch",
        "grep",
        "for-each-ref",
        "hash-object",
        "log",
        "ls-files",
        "ls-remote",
        "ls-tree",
        "merge-base",
        "merge-tree",
        "patch-id",
        "reflog",
        "remote",
        "rev-list",
        "rev-parse",
        "show-ref",
        "status",
        "symbolic-ref",
        "worktree",
    ),
    "gh": (
        "api",
        "api graphql",
        "api user",
        "auth login",
        "auth status",
        "pr checks",
        "pr edit",
        "pr list",
        "pr view",
        "repo view",
        "search issues",
    ),
}
# how many words after a program's name are its subcommand ("gh pr list"); any other program's is one ("git status")
SUBCOMMAND_WORDS = {"gh": 2}
MOST_WORDS = max(SUBCOMMAND_WORDS.values())  # the longest subcommand any program has, in words
# a subcommand's word ("status", "pr", "list"): nothing else is named
WORD = r"[a-z][a-z0-9-]*"
SUBCOMMAND = re.compile(WORD)
# git's options that come before its subcommand, each with its value: the folder it runs in and one-off settings
GIT_GLOBALS = ("-C", "-c")

# the other programs whose subcommand the record names, each a closed list: any other word after a program is never
# named, so nothing the person typed (a prompt, a path) can reach the record as one
NAMED = {
    "launchctl": ("bootout", "bootstrap", "disable", "enable", "print", "print-disabled"),
    "security": ("add-generic-password", "delete-generic-password", "find-generic-password"),
    "tmux": ("display", "kill-pane", "list-panes", "new-window", "select-pane", "select-window", "send-keys"),
}

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
if TYPE_CHECKING:
    from typing import Sequence


def find_subcommand(name: str, rest: Sequence[str]) -> tuple[int, list[str]]:
    """Find the subcommand in a git or gh command's words, and where it starts.

    rest is the words after the program's name. It's looked for past git's -C <folder> and -c <setting>, and its
    words are the plain words there, at most the program's SUBCOMMAND_WORDS.

    The one reading program_of and tools/runs_check.py both make.
    """
    i = 0
    while name == "git" and len(rest) > i + 1 and rest[i] in GIT_GLOBALS:
        i += 2  # git's folder and one-off settings: not the subcommand
    words: list[str] = []
    for a in rest[i : i + SUBCOMMAND_WORDS.get(name, 1)]:
        if not SUBCOMMAND.fullmatch(a):
            break
        words.append(a)
    return i, words


def program_of(argv: Sequence[str]) -> str:
    """Return a command's name for the read record: the program and its subcommand, nothing private.

    Such as "git status", "gh pr list" or "launchctl print", past git's -C <folder> and -c <setting>: for git
    and gh the plain words after it (RUNS checks them in the suite), for the programs in NAMED only a word in
    its list, for any other program its name alone. Never a path, a flag's value or anything else the person's
    text could be in.
    """
    name = os.path.basename(str(argv[0]))
    rest = [str(a) for a in argv[1:]]
    if name in NAMED:
        return f"{name} {rest[0]}" if rest and rest[0] in NAMED[name] else name
    if name not in RUNS:
        return name
    return " ".join([name, *find_subcommand(name, rest)[1]])


def is_unlisted(program: str) -> bool:
    """Whether a git or gh run has a subcommand that isn't on Shabash's list.

    program is as program_of names it, and the list is RUNS.
    """
    name, _, sub = program.partition(" ")
    return bool(sub) and name in RUNS and sub not in RUNS[name]  # not a shortcut: RUNS is the closed list, by name
