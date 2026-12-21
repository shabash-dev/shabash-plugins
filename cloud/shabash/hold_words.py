"""Tell a session what each of the person's blocks and picks holds a step to in a repo.

It's told once a chat before it refuses one and again only when it changes, with a to-do list or without
and whether Git reminders are on or off.

The words are the rulebook's (rulebook.HOLDS), so a rule that can refuse can't go untold. Part of the session-event
hook (session_event.py).
"""

from __future__ import annotations

import agentio, rulebook, standing_rules

TYPE_CHECKING = False
if TYPE_CHECKING:
    from prompt_note import Prompt

# what counts as a run, read from its exit code (commitchecks._exit_is_its): said before the first hold, once for both
RUNS = " A run counts on its own or with only `&&` after it; put `set -o pipefail;` before one you pipe."
HELD = "held here: "  # what each level's lines open with
BRING_IN = {"merge": "a merge, not a rebase", "rebase": "a rebase, not a merge, until the branch is on GitHub"}
# the rules whose hold names one of the helper's calls, and that call: each holds only where the chat's agent may make
# it without asking (before_tool._plan_first, _step_first; "": the helper set up at all, as approve_plan asks the
# person), so its line is said only there and never names a call the agent hasn't got
CALLS = {"R-plan-first": "save_plan", "R-step-first": "start_ask", "R-plan-approved": ""}


def values(root: str, level: str) -> dict[str, str]:
    """Return what fills the blanks in the rulebook's words for one repo.

    The repo is at root, where the agent takes git to level; "" where there is nothing to say: no check
    saved, or a git step or a merge that is the agent's.
    """
    import blocks, gates, gitwho, levers, repotop, taskbranch

    c = repotop.choices(root)
    into = (("the default branch", True), ("the chat's feature branch", False))
    return {
        "who": gitwho.HAND_TASK if level == "hand" else gitwho.STOP.get(level, ""),
        "theirs": " or ".join(name for name, main in into if not blocks.agent_merges(c, into_main=main)),
        "checks": ", ".join(f"`{x}`" for x in c["checks"]),
        "checks_main": ", ".join(f"`{x}`" for x in c["checks_main"]),
        "runs": RUNS,
        "bring_in": BRING_IN[taskbranch.bring_in()],
        "size": gates.budget_held(gates.repo_rules(root)),
        "plan": str(levers.PLAN_LINES),
    }


def lines(root: str, agent: str, github: bool) -> list[tuple[rulebook.Yes, str]]:
    """List each hold that's on for this agent in a repo, in words, with the rule it's told for.

    They're the lines of rulebook.HOLDS, filled, for the repo at root (on GitHub or not).
    """
    import kinds, repotop, string, work_level

    due = repotop.due(root)
    on = [
        (yes, needs, words)
        for ids, needs, words in rulebook.read_holds()
        if (github or needs in ("", "local"))
        and (yes := next((y for y in map(due.rule, ids) if y and agent in y.rule.agents and _holds(y, agent)), None))
    ]
    if not on:
        return []
    level = work_level.who_level(root)
    v, order = values(root, level), kinds.GIT_LEVELS
    out: list[tuple[rulebook.Yes, str]] = []
    for yes, needs, words in on:
        if needs and order.index(level) < order.index(needs):
            continue
        if any(name and not v[name] for _, name, _, _ in string.Formatter().parse(words)):
            continue
        told = any(RUNS in w for _, w in out)  # once for both kinds of check
        out.append((yes, words.format(**{**v, "runs": "" if told else RUNS})))
    return out


def _holds(yes: rulebook.Yes, agent: str) -> bool:
    """Say whether a rule that's on can hold this agent's step.

    One whose hold names a helper call (CALLS) holds only where the agent may make that call without asking
    (agentio.helper_ready, as the hold asks it)."""
    call = CALLS.get(yes.rule.id)
    return call is None or agentio.helper_ready(agent, call or None)


def roots(n: Prompt) -> dict[str, bool]:
    """Return the repos this session's steps can be held in, and whether each is on GitHub.

    That's the one it's in, or each of the folder of repos it started in.
    """
    import gitwho

    at = {r["path"]: bool(r.get("github")) for r in n.start["known"]} if n.start else {}
    return {**at, **({n.w.folder: gitwho.on_github(n.w.project)} if n.w else {})}


def part(n: Prompt) -> str | None:
    """Write the note's lines about holds that this session hasn't been told, or None when there are none.

    They go by level, the repos held to the same ones named together where the chat has several.
    """
    agent, at = agentio.profile(n.e).id, roots(n)
    by: dict[tuple[str, ...], tuple[list[rulebook.Yes], list[str]]] = {}
    for root, github in at.items():
        new = [
            (yes, words)
            for yes, words in lines(root, agent, github)
            if standing_rules.standing(n.home, n.sid, None, yes.rule.id, words, yes, root)
        ]
        if new:
            by.setdefault(tuple(w for _, w in new), ([y for y, _ in new], []))[1].append(root)
    out: list[str] = []
    for words, (rules, held) in by.items():
        where = f"In {', '.join(f'`{r}`' for r in held)}: " if len(at) > 1 else ""
        for level in rulebook.LEVELS:
            said = [(y, w) for y, w in zip(rules, words) if y.rule.level == level]
            if said:
                out.append(said[0][0].tell(where + HELD + " ".join(w for _, w in said)))
                standing_rules.whole(out[-1])
    return " ".join(out) or None
