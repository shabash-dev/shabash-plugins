"""A switch as the person has it in Settings, keep going's included. Part of the prompt hook (session_event.py)."""

from __future__ import annotations

import flags  # the hooks' shared modules, most of them copies of the engine's


def person_on(home: str, switch: str) -> bool:
    """A switch the person has on in Settings, saved under its name in shabash.config.json (flags.person_on):
    keep_going and design_checks."""
    return flags.person_on(switch, home)


def going_on(home: str) -> bool:
    """Keep going is on in the person's Settings (keep_going)."""
    return person_on(home, "keep_going")
