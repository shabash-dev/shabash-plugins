"""The line the person sees in Claude Code's chat when Shabash steps in: `◆ Shabash` in teal, then what it did.

The person can always tell what comes from Claude and what comes from Shabash. A hook's
note to Claude (additionalContext, a Stop's reason) is written for Claude; this line is for the person, in the
hook's `systemMessage`, which Claude Code shows and Claude doesn't read. One line a moment, each on its own row, only where Shabash changed
what happens (a thread started or asked about, Claude sent on or back, a step held, hidden text flagged) or did git
work for a thread (a branch named, a commit or PR linked, a merge let through); ticks and reminders say nothing.
One line is about neither: whose macOS popup may come, once a Mac (POPUP).
Claude Code only: Codex and Cursor show a hook's message differently.

The words are all in chat_lines. A hold's line is a chat_lines.Card: under it go what the person can do, the link they
need and where the setting that held the step lives, each on a line of its own.

Each part of a hook that steps in calls say(); the place that prints the hook's answer calls add(), or alone() when
the hook tells the agent nothing. A hook runs once per event, so what was said belongs to this event alone."""

from __future__ import annotations

import re

import agents  # which agents show a hook's systemMessage (Profile.shows_line)
import chat_lines  # every line's words, and where each setting lives
import levers

TYPE_CHECKING = False  # typing is for the type checker only: a hook loads this on every event
if TYPE_CHECKING:
    from records_thread import HookAnswer
    from session_types import Event

TEAL, BOLD, OFF = "\033[38;2;127;209;199m", "\033[1m", "\033[0m"  # Shabash's teal, and bold
# a line about a rule: a faint background by its level and the level's word, dimmed, at its end. Each background is dark
# enough that the teal reads on it in a light terminal and a dark one alike, since a hook can't tell which the person
# uses
LEVEL_BACKGROUNDS = {
    "P0": "\033[48;2;58;34;36m",  # red: safety
    "P1": "\033[48;2;58;49;32m",  # amber: how work ships
    "P2": "\033[48;2;31;42;58m",  # blue: craft
}
DIM = "\033[22m\033[38;2;162;168;180m"  # the level's word and a card line's label: not bold, grey
_said: list[str] = []


def say(text: str, first: bool = False) -> None:
    """What Shabash did at this moment, in the person's words, as a sentence, for the line. first: it leads the line,
    before what was said earlier in this event (a thread's branch, which a long line must never cut)."""
    if first:
        _said.insert(0, text)
    else:
        _said.append(text)


def said() -> list[str]:
    """What this event said so far, in order: a copy, so the caller can't change it."""
    return list(_said)


def back_to(before: list[str]) -> None:
    """What this event said is put back to before (said()): words built only to be read, never acted on (a note built
    again after a rewind: standing_rules.rewound), add no line."""
    _said[:] = before


def forget() -> None:
    """What this event said so far is taken back: a step refused after a check let it through says only the refusal."""
    _said.clear()


def clean(text: str) -> str:
    """Thread and step names are anyone's words: no escape codes or control characters reach the terminal, and a
    newline in one never makes a second line."""
    return re.sub(r"\s+", " ", re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|[\x00-\x08\x0b-\x1f\x7f]", "", text)).strip()


def line(level: str | None = None, under: tuple[tuple[str, str], ...] = ()) -> str | None:
    """This event's moments in teal, the first beside ◆ Shabash and each later one on a line of its own under it, each
    cut to levers.SHABASH_LINE_CHARS; None when nothing was said. The moments are taken, so a second call says nothing.
    level: the rule's level (rulebook.LEVELS) when the answer is about one, which tints the first line and ends it with
    the level's word (rulebook.LEVEL_WORDS). under: the card's lines below them (card), each its label and words, lined
    up under the words above; a link is never cut."""
    parts = [x for x in (clean(s) for s in _said) if x]
    _said.clear()
    if not parts:
        return None
    text = parts[0]
    if level is None:
        head = f"{TEAL}{BOLD}◆ Shabash{OFF}{TEAL}  {_cut(text)}{OFF}"
    else:
        import rulebook  # only for a line about a rule: most events say nothing

        bg = LEVEL_BACKGROUNDS[level]
        head = f"{TEAL}{BOLD}{bg}◆ Shabash{OFF}{bg}{TEAL}  {_cut(text)}{DIM} · {rulebook.LEVEL_WORDS[level]}{OFF}"
    width = max((len(label) for label, _ in under), default=0)
    rows = [f"{INDENT}{TEAL}{_cut(x)}{OFF}" for x in parts[1:]]
    rows += [
        f"{INDENT}{DIM}{label.ljust(width)}{OFF}  {TEAL}{words if label == chat_lines.LINK else _cut(words)}{OFF}"
        for label, words in ((label, clean(words)) for label, words in under)
        if words
    ]
    return "\n".join([head, *rows])


INDENT = " " * len("◆ Shabash  ")  # a card's lines start under the line's words


def _cut(text: str) -> str:
    """Words cut to the line's length, with an ellipsis where they were cut.

    The length is levers.SHABASH_LINE_CHARS."""
    if len(text) <= levers.SHABASH_LINE_CHARS:
        return text
    return text[: levers.SHABASH_LINE_CHARS - 1].rstrip() + "…"


def card(told: tuple[str, ...]) -> tuple[tuple[str, str], ...]:
    """What goes under a hold's line: what to do, the link, and where its setting lives.

    It's read from a chat_lines.Card said this event. The setting's place, in chat_lines.PLACES, is the card's own, else
    the one of the rule of what the agent is told (told); an event that held no step has nothing under its line."""
    cards = [s for s in _said if isinstance(s, chat_lines.Card)]
    if not cards:
        return ()
    place = next((c.place for c in cards if c.place), "") or _place_of(told)
    where = chat_lines.PLACES.get(place)
    return (*(f for c in cards for f in c.facts), *(((chat_lines.SETTING, where),) if where else ()))


def _place_of(told: tuple[str, ...]) -> str:
    """The place of the setting behind what the agent is told.

    That's its rule's own PLACES key, as for a switch two rows share, else its rule's one control; "" for a rule that's
    always on, or that more than one setting turns on."""
    for r in (getattr(t, "rule", None) for t in told):
        if r is None:
            continue
        if r.id in chat_lines.PLACES:
            return str(r.id)
        if len(r.control) == 1 and r.control[0] in chat_lines.PLACES:
            return str(r.control[0])
    return ""


def shows(e: Event) -> bool:
    """Whether the event's agent shows the person a hook's line, as Claude Code's chats do."""
    return agents.get_profile(agents.find_agent(e)).shows_line


def level_of(told: tuple[str, ...]) -> str | None:
    """The strictest level among the rules of what the agent is told (each a rulebook.Said, which carries its rule),
    by the rulebook's own order, where the stricter wins; None when none of it is about a rule."""
    levels = {r.level for r in (getattr(t, "rule", None) for t in told) if r is not None}
    if not levels:
        return None
    import rulebook

    return next(lv for lv in rulebook.LEVELS if lv in levels)


def add(e: Event, out: HookAnswer, *told: str) -> HookAnswer:
    """out, the hook's answer, with this event's line as its systemMessage, in Claude Code's chats, and under a hold's
    line its card (card). told: what out tells the agent, whose rules give the line its level (level_of) and a hold its
    setting's place."""
    said = line(level_of(told), card(told))
    if said and shows(e):
        out["systemMessage"] = said
    return out


def alone(e: Event) -> HookAnswer | None:
    """This event's line as the hook's whole answer, for an event that tells the agent nothing (a commit linked, a
    merge let through, a Stop that sends nothing), or None when there's no line to show."""
    return add(e, {}) or None
