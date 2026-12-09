"""The folders that make a chat Shabash's (Robin, 8 Dec: "shabash should not be present in the agentic sessions on repos
unselected"): the one the hooks keep for it, and the work copies of the repos the person ticked. Asked by the hooks as
each event comes (plugin/hooks/whose_chat.py), and by the copy of your chats after a Refresh (archive.py).

Imports only what the hooks carry, so they carry a copy of this (plugin/hooks/chatfolders.py, mac/build.sh)."""

from __future__ import annotations

import os

import flags, own, reads

TYPE_CHECKING = False  # the hook before every tool step imports this: typing is the type checker's
if TYPE_CHECKING:
    from typing import Iterable, Iterator, Sequence

KEPT = "chat-folders"  # <session>: what chat_place.chat_cwd keeps for a chat at each event (kept)


def kept(home: str, sid: str) -> tuple[str, str] | None:
    """(the folder kept for a chat, the ticked repo that folder is a work copy of, else the folder again), or None with
    nothing kept: the file's first and second line."""
    try:
        with own.open_text(os.path.join(home, KEPT, sid)) as fh:
            lines = fh.read().strip().split("\n")
    except (OSError, ValueError):  # never worked anywhere a hook saw, or a file that isn't text
        return None
    return lines[0], lines[-1]


def still_kept(home: str, sid: str, allowed: Sequence[object]) -> bool:
    """What's kept for the chat is in a folder that's still ticked. allowed: the ticked list (flags.allowed_folders)."""
    k = kept(home, sid) if sid else None
    return k is not None and bool(k[1]) and flags.in_folders(k[1], allowed)


def _points_back(dot_git: str, entry: str, why: str) -> bool:
    """Whether the copy's .git file (`gitdir: <its entry in the repo's .git/worktrees>`) names entry: the folder is
    still that repo's copy (Robin, 9 Dec: yes). False when it's gone, a folder (a repo of its own), or names another
    entry, so the folder doesn't count as the ticked repo's."""
    copy = reads.at(os.path.dirname(dot_git), why)
    try:
        with copy.open_text(".git") as fh:
            said = fh.read(4096).strip()
        if not said.startswith("gitdir:"):
            return False
        back = os.path.join(os.path.dirname(dot_git), said[len("gitdir:") :].strip())  # relative with useRelativePaths
        # the same folder on disk: realpath keeps the case it's given, and a repo ticked as caserepo is CaseRepo
        return os.path.samefile(back, entry)
    except (OSError, ValueError):  # gone, a folder, names an entry that's gone, or closed to this person
        return False


def copies(known: Iterable[str], why: str, allowed: Sequence[object]) -> Iterator[tuple[str, str]]:
    """(a work copy, the ticked repo it was made from: `git worktree add`) for every copy of the ticked repos, wherever
    the copy is. Found from the ticked repos' side, in the file git keeps there for each (.git/worktrees/<name>/gitdir,
    which names the copy's .git), and that .git file read to check it names the same entry back (_points_back): a copy
    removed without `git worktree prune` leaves its entry, and its folder can since hold another repo. No other file in
    a copy is read, and no git runs. The repos are the ticked folders and the ones of known inside them. why: the
    reason recorded (reads.REASONS), one line for each ticked folder, and one for each copy's folder whose .git file is
    read. allowed: the ticked list (flags.allowed_folders)."""
    tops = [os.path.realpath(os.path.expanduser(a)) for a in allowed if isinstance(a, str) and a]
    repos = dict.fromkeys([*tops, *(os.path.realpath(x) for x in known)])
    for top in dict.fromkeys(tops):
        place = reads.at(top, why)  # one line for the ticked folder, with each file read in it
        read: list[str] = []
        found: list[tuple[str, str]] = []
        for repo in repos:
            if not flags.within(repo, top):  # both real paths: found once, above
                continue
            made = os.path.join(repo, ".git", "worktrees")
            try:
                entries = [os.path.join(made, x) for x in place.listdir(made)] if place.isdir(made) else []
            except OSError:  # removed just now, or closed to this person: no copy can be found from it
                entries = []
            for entry in entries:
                f = os.path.join(entry, "gitdir")
                try:
                    with place.open_text(f, counted=False) as fh:
                        said = fh.read().strip()
                except (OSError, ValueError):  # a copy being made or removed
                    continue
                read.append(f)
                # relative to its own folder with worktree.useRelativePaths
                dot_git = os.path.realpath(os.path.join(entry, said))
                if _points_back(dot_git, entry, why):
                    found.append((os.path.dirname(dot_git), repo))
        if read:
            place.files(read)
        else:
            place.looked()
        yield from found
