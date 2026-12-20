"""Read whether the person has a switch on, keep going's included.

Part of the session-event hook (session_event.py).
"""

from __future__ import annotations

import flags  # the hooks' shared modules, most of them copies of the engine's


def person_on(home: str, switch: str) -> bool:
    """Whether the person has a switch on, by the name it's saved under.

    It's in shabash.config.json (flags.person_on): keep_going and design_checks.
    """
    return flags.person_on(switch, home)


def going_on(home: str) -> bool:
    """Whether the person has keep going on.

    Its switch is keep_going.
    """
    return person_on(home, "keep_going")
