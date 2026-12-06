"""The prompt hook's types (session_event.py and its parts), for the type checker alone: each part imports them under
TYPE_CHECKING, which is never true as a hook runs, so nothing loads this module or typing on a prompt."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable, Dict, Optional, Tuple

__all__ = ["Any", "Callable", "Dict", "Optional", "Tuple", "Event", "Place", "PlaceFn"]

if TYPE_CHECKING:  # records.py is the engine's: an installed hooks folder has no copy, so it's never loaded here
    from records import HookEvent as Event  # the hook's input, in Claude's shape (agentio.normalize)
    from records import Project

Place = Tuple["Project", str, Optional[str], bool]  # where(): (project, its folder, branch, on the default branch)
PlaceFn = Callable[[], Optional[Place]]  # place_of(): where(), asked once
