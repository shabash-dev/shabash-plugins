"""Read and update what's saved for one repo in the person's choices, given as a record.

A record is one repo's entry in repo-choices.json, or its team's within it. Nothing here opens the file or saves:
repochoices.py keeps it, takes each save's turn, and says what every field means.

  read_ids(given)           the ids in a saved list
  read_commands(given)      the commands in one
  read_checks_left(d)       the earlier check commands an open checklist can still name
  keep_replaced(was, key, now)  what a save of new commands adds to those
  read_blocks(d)            the blocks a record turns on, and how far the agent takes git
  order_blocks(ids)         the blocks a save keeps, in the Workflow tab's order
  read_merges(d)            who merges, as picked in it
  describe_team(got)        the team's blocks beside the person's own, for the Workflow tab
  add_team(got, found)      the record with the team's blocks as last read

Standard library, base, blocks and kinds only: the hooks carry a copy (mac/build.sh).
"""

from __future__ import annotations

TYPE_CHECKING = False  # typing is for the type checker only: the hook before every tool step imports this
if TYPE_CHECKING:
    from typing import Dict, List, Mapping, Optional

    from kinds import GitWhoChoice, MergeWhoChoice
    from records_settings import RepoTeamBlocks

import blocks, kinds
from base import ensure_object


def read_ids(given: object) -> List[str]:
    """Return the ids in a saved value, leaving out anything blank or not text.

    repochoices writes them as a list of text: checks, blocks or repos.
    """
    return [x for x in given if isinstance(x, str) and x] if isinstance(given, list) else []


def read_commands(given: object) -> List[str]:
    """Return the commands in a saved choice, leaving out anything blank or not text.

    repochoices.change_command writes them as a list of text.
    """
    return [x for x in given if isinstance(x, str) and x.strip()] if isinstance(given, list) else []


def read_checks_left(d: Mapping[str, object]) -> List[List[str]]:
    """Return the earlier check commands in one repo's saved choices, without the empty ones.

    They're d's checks_left, each a list of commands.
    """
    given = d.get("checks_left")
    return [c for c in (read_commands(x) for x in given) if c] if isinstance(given, list) else []


def keep_replaced(was: Mapping[str, object], key: str, now: List[str]) -> Dict[str, object]:
    """Return the replaced check commands a save has to keep, or nothing when it replaces none.

    It's what a save of key's commands as now adds to checks_left: the checks they replace, which the open lists name
    until listends has rewritten each.

    checks_main names no step.
    """
    old, kept = read_commands(was.get(key)), read_checks_left(was)
    if key != "checks" or not old or old == now or old in kept:
        return {}
    return {"checks_left": [*kept, old]}


def read_blocks(d: Mapping[str, object]) -> "tuple[List[str], GitWhoChoice]":
    """Return the blocks a saved record turns on, and how far it lets the agent take git.

    d is the person's record or the team's, and how far is its who-does-git value.

    A block a newer build named isn't held here, and a value it saved, or a hand edit, is the default (blocks.who_of
    reads it only with the block added). Nor is one of blocks.BY_COMMANDS, which the commands alone turn on (repochoices.get_choices).
    """
    who = d.get("git_who")
    ids = [b for b in read_ids(d.get("blocks")) if b in blocks.IDS and b not in blocks.BY_COMMANDS]
    return ids, who if kinds.is_git_who_choice(who) else blocks.GIT_WHO_DEFAULT


def order_blocks(ids: List[str]) -> List[str]:
    """Return the blocks a save keeps of these, in the Workflow tab's order.

    Those of blocks.BY_COMMANDS aren't kept.
    """
    return [b for b in blocks.IDS if b in ids and b not in blocks.BY_COMMANDS]


def read_merges(d: Mapping[str, object]) -> "tuple[Optional[MergeWhoChoice], Optional[MergeWhoChoice]]":
    """Return who the person picked to merge into the feature branch and into main, None where they didn't.

    The picks are d's.

    One not picked, a newer build's value or a hand edit: None, so who merges is blocks.MERGE_DEFAULT's
    (blocks.agent_merges).
    """
    feature, main = d.get("merge_feature"), d.get("merge_main")
    return feature if kinds.is_merge_who_choice(feature) else None, main if kinds.is_merge_who_choice(main) else None


def describe_team(got: Mapping[str, object]) -> "Optional[RepoTeamBlocks]":
    """Return what a repo's team shares, beside the person's own, or None where it shares no blocks.

    got is the person's record for the repo, with the team's in it.
    """
    team = ensure_object(got.get("team"))
    (ids, who), (own_ids, own_who) = read_blocks(team), read_blocks(got)
    broken, on = team.get("broken") is True, got.get("team_on") is True
    if not ids and not broken:
        return None
    seen = read_ids(got.get("team_seen"))
    return {
        "blocks": [b for b in blocks.IDS if b in ids],
        "git_who": who,
        "on": on,
        "new": [b for b in blocks.IDS if b in ids and b not in seen] if on else [],
        "broken": broken,
        "own": own_ids,
        "own_git_who": own_who,
    }


def add_team(got: Mapping[str, object], found: "Optional[Mapping[str, object]]") -> "Optional[Dict[str, object]]":
    """Return a repo's choices with the team's blocks as last read, or None when they're as they were.

    A block the team took out is no longer seen, nor who-does-git once its value changed: each is new again.
    """
    was = ensure_object(got.get("team"))
    if found is None:
        now: "Dict[str, object]" = {}
    elif found.get("broken") is True:
        now = {**was, "broken": True}
    else:
        now = {k: found[k] for k in ("blocks", "git_who") if k in found}
    if now == was:
        return None
    there = read_ids(now.get("blocks"))
    if read_blocks(now)[1] != read_blocks(was)[1]:
        there = [b for b in there if b != "who-does-git"]
    return {**got, "team": now, "team_seen": [b for b in read_ids(got.get("team_seen")) if b in there]}
