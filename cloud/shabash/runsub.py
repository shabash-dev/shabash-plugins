"""Replaces text by pattern as Python does, without slowing down on a long run of characters.

It's re.sub without trying a pattern again from every place inside the run.

Some patterns can start a match at many places in one run (a key-like name after every "_" in "A_A_A_…", a long key
after every "-" in "a-a-a-…"), and each start that fails scans to the end of the run: n characters cost O(n²), and
8,000 underscores took the secret scrub before every AI request 2 s. When a pattern begins with a repeat that takes
every character of the run, whatever a later start in the run would match, the first start reaches by taking the
characters between, and the first start is further left; when the first start fails, every later one fails too. So
trying only the first possible start in each run finds the same leftmost match re.sub finds, and each run is read
once. A pattern is given with the run its matches start in and the places a match can start: both short patterns, each
read in one pass. A part with no run is searched as re.sub searches.

Standard library only: copied to plugin/scripts (redact) by mac/build.sh.
"""

from __future__ import annotations

import re
from typing import Callable, Iterable, List, Optional, Protocol, Sequence, Tuple


class Matcher(Protocol):
    """A compiled pattern, or anything that matches and searches as one does.

    redact's assignment is one.
    """

    def match(self, string: str, pos: int = ...) -> "Optional[re.Match[str]]": ...

    def search(self, string: str, pos: int = ...) -> "Optional[re.Match[str]]": ...

    def sub(self, repl: Callable[["re.Match[str]"], str], string: str) -> str: ...


class Starts:
    """A pattern searched only where a short pattern says one of its matches can begin.

    A pattern that opens with a lookbehind or \\b gives Python's re no text to skip ahead to, so search runs the
    whole pattern at every character: 2 MB of transcript took each of redact's key patterns 80 ms, the scrub 2 s. The
    short pattern (the key's prefix, such as sk-ant-) has one, and re skips to it in C. Every match begins where the
    short one matches, so trying the pattern there, from the left, finds the same leftmost match search finds. The
    short pattern is a fixed handful of characters, so each place costs it a few steps, and the text is read once.
    """

    def __init__(self, rx: "re.Pattern[str]", where: "re.Pattern[str]") -> None:
        self.rx, self.where = rx, where

    def match(self, string: str, pos: int = 0) -> "Optional[re.Match[str]]":
        return self.rx.match(string, pos)

    def search(self, string: str, pos: int = 0) -> "Optional[re.Match[str]]":
        w = self.where.search(string, pos)
        while w is not None:
            m = self.rx.match(string, w.start())
            if m is not None:
                return m
            w = self.where.search(string, w.start() + 1)
        return None

    def sub(self, repl: Callable[["re.Match[str]"], str], string: str) -> str:
        return self.rx.sub(repl, string)


# a run that can hold a match only when what follows it matches: (the run, what must follow it), or None
Gate = Optional[Tuple["re.Pattern[str]", "re.Pattern[str]"]]
# (the pattern, the run its matches start in or None, where in a run one can start, the gate, the replacement)
Part = Tuple[
    Matcher,
    Optional["re.Pattern[str]"],
    Optional["re.Pattern[str]"],
    Gate,
    Callable[["re.Match[str]"], Optional[str]],
]


def find_first_match(
    rx: Matcher,
    text: str,
    pos: int,
    run: "Optional[re.Pattern[str]]",
    start: "Optional[re.Pattern[str]]",
    gate: Gate = None,
) -> "Optional[re.Match[str]]":
    """Find a pattern's leftmost match from a place on, trying each run of characters only once.

    It's the match of rx at or after pos, as rx.search(text, pos) finds it, or None. In each run (from pos on), only
    its first possible start is tried. With a gate, only the gate's runs that what must follow them follows are looked
    in, each read once (a secret's name is followed by = or :, so a long name-like run with neither after it can hold
    no match).
    """
    if run is None or start is None:
        return rx.search(text, pos)
    spans: Iterable[Tuple[int, int]] = [(pos, len(text))]
    if gate is not None:
        outer, then = gate
        spans = (
            (max(pos, g.start()), g.end()) for g in outer.finditer(text, pos) if then.match(text, g.end()) is not None
        )
    for a, b in spans:
        for r in run.finditer(text, a, b):
            s = start.search(text, r.start(), r.end())  # the run's first possible start (it sees what's before the run)
            if s is not None:
                m = rx.match(text, s.start())
                if m is not None:
                    return m
    return None


def find_next_place(m: "re.Match[str]", replaced: bool) -> int:
    """Return where the search goes on after a match.

    That's its end. For one left as it is whose pattern names a `value`, it's the value's end: what the match took
    past it (a quoted text's other words) can hold a match of its own.
    """
    return m.end() if replaced or "value" not in m.re.groupindex else m.end("value")


def replace_parts(parts: Sequence[Part], text: str) -> str:
    """Replace every match of several patterns in one pass, as one pattern made of them would.

    It gives what re.sub gives for one pattern, or for an alternation written as parts in its order.

    Each time the leftmost match of any part (at the same start, the earlier part, as an alternation tries them),
    replaced by that part's replacement, or left as it is when that gives None, and the search goes on from
    find_next_place.
    """
    out: List[str] = []
    pos = 0
    # each part's next match from where it was last looked for (None: there's none), looked for again only once the
    # text before it has been replaced past where it starts
    ahead: List[Tuple[int, Optional["re.Match[str]"]]] = [(-1, None)] * len(parts)
    while True:
        best: Optional["re.Match[str]"] = None
        which = -1
        for i, (rx, run, start, gate, _) in enumerate(parts):
            looked, m = ahead[i]
            if looked < 0 or (m is not None and m.start() < pos):
                m = find_first_match(rx, text, pos, run, start, gate)
                ahead[i] = (pos, m)
            if m is not None and (best is None or m.start() < best.start()):
                best, which = m, i
        if best is None:
            break
        if best.end() == best.start():
            raise ValueError("a pattern matched nothing: runsub needs one that always takes a character")
        out.append(text[pos : best.start()])
        put = parts[which][4](best)
        pos = find_next_place(best, put is not None)
        out.append(text[best.start() : pos] if put is None else put)
    out.append(text[pos:])
    return "".join(out)
