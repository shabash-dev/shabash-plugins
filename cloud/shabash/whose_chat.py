"""Whether a chat is one Shabash is in (Robin, 8 Dec: "shabash should not be present in the agentic sessions on repos
unselected"). Asked once, as each hook, the status line and the helper starts: in any other chat they say, send, write
and copy nothing, and the hook before a tool runs only refuses what the person's own blocks refuse in a ticked repo and
changes to Shabash's own files (before_tool.held). It's worked out again each time, so a folder ticked or unticked in
the middle of a chat counts from that chat's next event."""

from __future__ import annotations

import os

import agentio, chatfolders, flags, reads  # the hooks' shared modules, copies of the engine's where it has one

TYPE_CHECKING = False  # the hook before every tool step imports this: typing is the type checker's
if TYPE_CHECKING:
    from typing import Mapping


def ours(e: Mapping[str, object]) -> bool:
    """Whether Shabash is in this event's chat (_ours). Until that's yes, a failure is written down without its words
    (agentio.trace)."""
    agentio.OUTSIDE[:] = [True]
    _COPIES.clear()  # each event asks afresh: the helper outlives many, and a copy is made or removed between two
    yes = _ours(e)
    if yes:
        agentio.OUTSIDE.clear()
    return yes


def _ours(e: Mapping[str, object]) -> bool:
    """Any one of these, the ones that look at least first:

    it's a cloud or server chat     cloudinbox hands on only the ones it placed in a ticked repo
    its folder is ticked            by name: the folder itself is never looked at
    the folder kept for it is       it worked in a ticked repo, and stepped out of it (chat_place.chat_cwd)
    Shabash opened it               by its session ID, or the mark its first prompt carries (openedchats)
    its folder is a work copy       of a ticked repo, wherever the copy is (copy_of)

    Its folders are the one the event is in and every one its window has open (Cursor's workspace_roots)."""
    if e.get("cloud") is True:
        return True
    open_in, sid = e.get("workspace_roots"), agentio.session_id(e)
    folders = [f for f in (e.get("cwd"), *(open_in if isinstance(open_in, list) else ())) if f and isinstance(f, str)]
    if _ticked(folders):
        return True
    return (
        chatfolders.still_kept(flags.home(), sid, flags.allowed_folders())
        or _opened(sid, e.get("prompt"))
        or _first_copy(folders) is not None
    )


def first(folders: list[str]) -> str | None:
    """The first of these that's ticked, else the first that's a work copy of a ticked repo."""
    return _ticked(folders) or _first_copy(folders)


def _ticked(folders: list[str]) -> str | None:
    allowed = flags.allowed_folders()
    return next((f for f in folders if flags.in_folders(f, allowed)), None)


def _first_copy(folders: list[str]) -> str | None:
    return next((f for f in dict.fromkeys(folders) if copy_of(f)), None)


def _opened(sid: str, prompt: object) -> bool:
    import openedchats

    return openedchats.is_ours(sid) or openedchats.sent(prompt)


def takes(folder: str | None, why: str) -> bool:
    """Whether a git step run in folder is one of a ticked repo's, so its blocks hold it: the folder is ticked, or it's in
    a work copy of a ticked repo, wherever the copy is (Robin, 8 Dec: yes). Recorded as flags.ticked is."""
    if not folder or flags.ticked(folder, why):
        return bool(folder)
    if not copy_of(folder):
        return False
    reads.gate(folder, why)
    return True


# this event's answer for the ticked folders it was asked with: each work copy of them, and its repo
_COPIES: dict[tuple[str, str], list[tuple[str, str]]] = {}


def copy_of(folder: str) -> str | None:
    """The ticked repo folder is in a work copy of, when the copy is outside the folders the person ticked
    (chatfolders.copies): among the ticked folders and the repos in them that the app's last build knew. Looked up
    once an event."""
    home = flags.home()
    allowed = flags.allowed_folders()
    key = home, repr(allowed)
    if key not in _COPIES:
        _COPIES[key] = _copies(home, allowed)
    here = os.path.realpath(folder)
    return next((repo for copy, repo in _COPIES[key] if flags.within(here, copy)), None)


def _copies(home: str, allowed: list[object]) -> list[tuple[str, str]]:
    import chat_place

    try:
        known = [x for p in chat_place.data_projects(home) for x in p.get("paths") or []]
    except (OSError, ValueError):  # no data.json yet, or mid-write
        known = []
    known += [r["path"] for r in chat_place.places_repos(home)]
    return list(chatfolders.copies(known, "chat-tracking", allowed))
