"""Keep teammates' commits on GitHub that a session's branch lacks, for the agent's hook to read.

A build finds them (branch_incoming.py) and saves them in ~/.shabash/incoming.json by session ID, whole each time, so a
session that has them all isn't in it. The hook reads its own session's (plugin/hooks/branch_news.py). The hooks carry a
byte copy of this file, so it imports only what they have.
"""

from __future__ import annotations

import os
import own

TYPE_CHECKING = False  # true only for a type checker: the import below is for hints
if TYPE_CHECKING:
    from records_chats import Incoming, IncomingCommit

FILE = "incoming.json"  # in the data folder: {session ID: [Incoming]}


def _read_commit(v: object) -> IncomingCommit | None:
    """Read one saved commit back, or None when it isn't one."""
    if isinstance(v, dict) and isinstance(by := v.get("by"), str) and isinstance(title := v.get("title"), str):
        return {"by": by, "title": title}
    return None


def read_saved(home: str, sid: str) -> list[Incoming]:
    """Return the commits a session's branches lack, as the app last saved them, none before it has."""
    kept = (own.read_dict(os.path.join(home, FILE)) or {}).get(sid)
    out: list[Incoming] = []
    for x in kept if isinstance(kept, list) else []:
        if not isinstance(x, dict):
            continue
        branch, ref, tip, commits = x.get("branch"), x.get("ref"), x.get("tip"), x.get("commits")
        if isinstance(branch, str) and isinstance(ref, str) and isinstance(tip, str) and isinstance(commits, list):
            found = [c for v in commits if (c := _read_commit(v))]
            if found:
                out.append({"branch": branch, "ref": ref, "tip": tip, "commits": found})
    return out
