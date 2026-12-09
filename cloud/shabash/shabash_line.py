"""The line the person sees in Claude Code's chat when Shabash steps in: `◆ Shabash` in teal, then what it did.

Robin, 20 Oct, after a pilot call: "I want to know what's coming from Claude and what's coming from Shabash." A hook's
note to Claude (additionalContext, a Stop's reason) is written for Claude; this line is for the person, in the
hook's `systemMessage`, which Claude Code shows and Claude doesn't read. One line a moment, only where Shabash changed
what happens (a thread started or asked about, Claude sent on or back, a step held, hidden text flagged) or did git
work for a thread (a branch named, a commit or PR linked, a merge let through); ticks and reminders say nothing.
One line is about neither: whose macOS popup may come, once a Mac (POPUP).
Claude Code only: Codex and Cursor show a hook's message differently.

Each part of a hook that steps in calls say(); the place that prints the hook's answer calls add(), or alone() when
the hook tells the agent nothing. A hook runs once per event, so what was said belongs to this event alone."""

from __future__ import annotations

import re

import agents  # which agents show a hook's systemMessage (Profile.shows_line)
import levers

TYPE_CHECKING = False  # typing is for the type checker only: a hook loads this on every event
if TYPE_CHECKING:
    from records import HookAnswer
    from session_types import Event

TEAL, BOLD, OFF = "\033[38;2;127;209;199m", "\033[1m", "\033[0m"  # the colour of option A, Robin's pick (20 Oct)
# a line about a rule: a faint background by its level and the level's word, dimmed, at its end (Robin, 15 Nov: option
# F). Each background is dark enough that the teal reads on it in a light terminal and a dark one alike, since a hook
# can't tell which the person uses
LEVEL_BACKGROUNDS = {
    "P0": "\033[48;2;58;34;36m",  # red: safety
    "P1": "\033[48;2;58;49;32m",  # amber: how work ships
    "P2": "\033[48;2;31;42;58m",  # blue: craft
}
DIM = "\033[22m\033[38;2;162;168;180m"  # the level's word: not bold, grey
_said: list[str] = []

# the words the person sees when a hold refuses a step, here and in the cloud hook (cloud/cloud_hook.mjs, held equal by
# tests/test_cloud_hook.py)
HELD_ROUTE = "Held a merge made around gh pr merge"
HELD_OPENED = "Held a PR opened around gh pr create"  # a PR opened through the API (mergeroutes)
HELD_MARKED_READY = "Held a PR marked ready around gh pr ready"  # a mark-ready through the API (mergeroutes)
HELD_HISTORY = "Held a step that would write over GitHub's history"
HELD_CHOICE = "Held a git step that goes against your Merge or Rebase"  # historygate's R-bring-in-choice
HELD_PUSH = "Held the push: you merge PRs into that branch"  # pushgate
HELD_SIZE = "Held the PR: it's over the team's size"
HELD_YOURS = "Held a git step that's yours"  # past the person's Who does git (whogate)
HELD_SHORTCUT = "Held a commit that adds a known shortcut"  # qualitygate
HELD_PLAN = "Held an edit until its plan is saved"  # before_tool._plan_first
HELD_STEP = "Held a commit until one of its steps is started"  # before_tool._step_first
HELD_MERGE, HELD_READY = "Held the merge", "Held marking the PR ready"  # then ": " and what holds it
SENT_NEXT = "Sent Claude on to its next step: "  # then the step
# macOS's popup about Claude Code, which people take for Shabash's (prompt_note.say_popup)
POPUP = "If macOS says a number like 2.1.337 wants to control Terminal, that's Claude Code. Don't Allow is fine."

# words that keep their capital after " · ", where each later moment starts lowercase
NAMES = ("Claude", "Shabash", "GitHub")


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


def line(level: str | None = None) -> str | None:
    """This event's moments as one teal line, cut to levers.SHABASH_LINE_CHARS, or None when nothing was said; the
    moments are taken, so a second call says nothing. level: the rule's level (rulebook.LEVELS) when the answer is
    about one, which tints the line and ends it with the level's word (rulebook.LEVEL_WORDS)."""
    parts = [x for x in (clean(s) for s in _said) if x]
    _said.clear()
    text = " · ".join([*parts[:1], *(_joined(x) for x in parts[1:])])
    if not text:
        return None
    if len(text) > levers.SHABASH_LINE_CHARS:
        text = text[: levers.SHABASH_LINE_CHARS - 1].rstrip() + "…"
    if level is None:
        return f"{TEAL}{BOLD}◆ Shabash{OFF}{TEAL}  {text}{OFF}"
    import rulebook  # only for a line about a rule: most events say nothing

    bg = LEVEL_BACKGROUNDS[level]
    return f"{TEAL}{BOLD}{bg}◆ Shabash{OFF}{bg}{TEAL}  {text}{DIM} · {rulebook.LEVEL_WORDS[level]}{OFF}"


def level_of(told: tuple[str, ...]) -> str | None:
    """The strictest level among the rules of what the agent is told (each a rulebook.Said, which carries its rule),
    by the rulebook's own order, where the stricter wins; None when none of it is about a rule."""
    levels = {r.level for r in (getattr(t, "rule", None) for t in told) if r is not None}
    if not levels:
        return None
    import rulebook

    return next(lv for lv in rulebook.LEVELS if lv in levels)


def _joined(part: str) -> str:
    """A moment after the line's first, starting lowercase, as one sentence goes on, unless it starts with a name."""
    word = re.match(r"\w*", part)
    return part if word and word.group(0) in NAMES else part[:1].lower() + part[1:]


def add(e: Event, out: HookAnswer, *told: str) -> HookAnswer:
    """out, the hook's answer, with this event's line as its systemMessage, in Claude Code's chats. told: what out tells
    the agent, whose rules give the line its level (level_of)."""
    said = line(level_of(told))
    if said and agents.get(agents.of(e)).shows_line:
        out["systemMessage"] = said
    return out


def alone(e: Event) -> HookAnswer | None:
    """This event's line as the hook's whole answer, for an event that tells the agent nothing (a commit linked, a
    merge let through, a Stop that sends nothing), or None when there's no line to show."""
    return add(e, {}) or None
