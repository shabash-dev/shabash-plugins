"""A commit that adds a known shortcut waits (Robin, 20 Nov: quality by default; E53, E54; P1), where the person added
the no-shortcuts block for the repo (blocks.py; Robin, 3 Dec: none until added). Read from the same lines the key
check reads (keygate.added: one read of what the commit adds, on this Mac, nothing kept or sent), and only those: code
already in the repo and lines the commit moves never count, so a repo is held only to not getting worse, and an
untyped one is never asked for types (shortcut_lines.py says which kinds, by each file's language).

The way past, as for every P1 hold: the agent writes why. A line `Kept: <file>:<line> <why>` in the commit's message
lets that one line through, where history and the PR's reviewer see it; a comment in the code never does."""

from __future__ import annotations

import re

TYPE_CHECKING = False
if TYPE_CHECKING:
    from rulebook import Said

SHOWN_MAX = 3  # the most lines a refusal names: the rest are counted, so the reason stays short
KEPT = re.compile(r"(?:^|[\s=])Kept:\s*(\S+?):(\d+)\s+\S")  # `Kept: app/gh.py:12 <why>`, with a why; -m or --message=


def kept(words: list[str]) -> set[tuple[str, int]]:
    """Each (file, line) the commit's message keeps, with its reason, from the command's words: its -m and --message=
    values. A message in a file (-F) isn't read, so the refusal says to put the line in -m."""
    return {(m.group(1), int(m.group(2))) for m in KEPT.finditer(" ".join(words))}


def held(got: tuple[list[str], str]) -> Said | None:
    """The refusal of a commit whose added lines take a known shortcut the message doesn't keep, or None. got: the
    command's words and the lines it adds (keygate.added)."""
    import rulebook, shortcut_lines

    words, diff = got
    ok = kept(words)
    found = [f for f in shortcut_lines.found(diff) if (f.path, f.line) not in ok]
    if not found:
        return None
    named = "; ".join(f"`{f.path}` line {f.line}: {shortcut_lines.KINDS[f.kind]}" for f in found[:SHOWN_MAX])
    more = f" (and {len(found) - SHOWN_MAX} more)" if len(found) > SHOWN_MAX else ""
    first = found[0]
    return rulebook.held(
        "R-new-shortcuts",
        f"this commit adds {len(found)} known shortcut{'s' if len(found) > 1 else ''}{more}: {named}. Fix each line, "
        "then commit again. If one truly can't change, add a line to the commit's message (with -m) saying why, like "
        f"`Kept: {first.path}:{first.line} <why>`.",
    )
