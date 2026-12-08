"""The person's own choices for each repo, kept on this Mac and never in the repo (Robin, 3 Nov: anyone who can push to
the repo could write a committed file).

  get(root)                 {"checks": [command, ...]} for the repo at root
  near(path)                the same for a folder in no git checkout: its own, or the nearest folder above it with any
  set_choice(root, key, v)  saves one, from Settings or the rules map
  set_checks(root, req, rel) the checks the repo gets on every change and before a release, from Repos → Workflow
  set_blocks(root, ids)     the blocks the person added for the repo (blocks.py), from Repos → Workflow
  set_git_who(root, value)  how far their agent takes git there, the who-does-git block's value, from the same tab
  team_each(roots)          what each repo's team shares in its .shabash/blocks.json, beside the person's own, for that tab
  set_team(root, found)     the team's blocks as last read from the default branch (teamblocks.py)
  use_team(root)            Use these: the team's blocks hold for the person too, and follow the team's file from then on
  see_team(root, ids)       which of the team's blocks the person has seen, so a later one shows as new until then
  turn_off(root)            Turn all off: the person's own and the team's, for them only
  kind_set(saved, paths)    the kind pressed for a project's folders; set_kind(paths, kind) saves it, None takes it out
  file()                    where they're kept; Claude changing it is refused (before_tool.py)

  checks       the commands Claude runs after its last edit before a commit there (commitchecks.py)
  checks_main  the commands Claude runs after its last edit before it merges a PR into the default branch there
               (a merge of origin's default branch in since needs only checks run after it: commitchecks.merge_held)
               (commitchecks.merge_held; Robin, 19 Nov: the suite once, before main, not at every commit)
  blocks       the ids of the blocks the person added for the repo (blocks.IDS): every hook refusal of a commit, push,
               PR or merge holds only where its block is here (Robin, 3 Dec: none until added), or in the team's once
               the person uses them: get() gives both, the one place every hook, note and cloud copy reads them
  team         {"blocks", "git_who", "broken"}: the team's, as last read; broken: its file there now can't be read, so
               what it said before that stays
  team_on      the person pressed Use these (Robin, 7 Dec); nothing of the team's holds before
  team_seen    the team's blocks the person has seen since
  git_who      the who-does-git block's value (kinds.GIT_WHO_CHOICES), unset until picked (blocks.GIT_WHO_DEFAULT)
  kind         "own" or "team", Treat as mine or as a team's, under each folder of its project (gitwho.repo_kind)
  required     the ids of the checks this repo gets on every change, read by standard(); not there until chosen here,
               so your choice for every repo (checks.json's standard) holds (Robin, 24 Nov: the Workflow tab is the
               repo picked, nothing wider)
  release      the same, before a release

Kept in ~/.shabash/repo-choices.json by the repo's real path: its main checkout's, which every checkout of it reads
(gitplace.main_checkout, repotop.choices). Standard library, blocks, flags and own only: the hooks carry a
copy (mac/build.sh).
"""

from __future__ import annotations
from base import ValueProblem, obj  # ValueProblem: a failure whose words are for the person (base.Problem)

import os, threading

TYPE_CHECKING = False  # typing is for the type checker only: the hook before every tool step imports this
if TYPE_CHECKING:
    from typing import Callable, Dict, List, Mapping, Optional, TypedDict

    from kinds import GitWhoChoice
    from records import RepoChoicesRepo, RepoTeamBlocks

    Choices = RepoChoicesRepo  # a repo's choices, as get() gives them; repotop names it too

    class Standard(TypedDict):
        """The checks a repo gets, by check id, as standard() gives them."""

        required: List[str]  # on every change
        release: List[str]  # before a release


import blocks, flags, kinds, own

KEYS = ("checks", "checks_main")
STANDARD = ("required", "release")  # the checks the repo gets, by check id (set_checks)
KINDS = ("own", "team")  # what Treat as mine and Treat as a team's save


def file() -> str:
    return os.path.join(flags.home(), "repo-choices.json")


def saved_all() -> Dict[str, object]:
    """The whole file, read once by a caller that asks about many repos (kind_set)."""
    return own.read_dict(file()) or {}  # none yet, or cut off: no choices made


def get(root: object) -> Choices:
    return _of(saved_all(), root)


def get_each(roots: List[str]) -> List[Choices]:
    """get() for each root, the file read once."""
    saved = saved_all()
    return [_of(saved, r) for r in roots]


def _of(saved: Mapping[str, object], root: object) -> Choices:
    got = _entry(saved, root)
    mine, who = _held(got)
    if got.get("team_on") is True:
        team, theirs = _held(obj(got.get("team")))
        if "who-does-git" in team:  # both hold it: the stricter; only the team does: the team's
            who = blocks.both_allow(who, theirs) if "who-does-git" in mine else theirs
        mine = [b for b in blocks.IDS if b in mine or b in team]
    return {
        "checks": _commands(got.get("checks")),
        "checks_main": _commands(got.get("checks_main")),
        "blocks": mine,
        "git_who": who,
    }


def _entry(saved: Mapping[str, object], root: object) -> Mapping[str, object]:
    """What's kept for the repo at root, {} for none."""
    return obj(saved.get(os.path.realpath(root))) if isinstance(root, str) and root else {}


def _held(d: Mapping[str, object]) -> "tuple[List[str], GitWhoChoice]":
    """The blocks d names and its who-does-git value, the person's or the team's: a block a newer build named isn't held
    here, and a value it saved, or a hand edit, is the default (blocks.who_of reads it only with the block added)."""
    who = d.get("git_who")
    ids = [b for b in _ids(d.get("blocks")) if b in blocks.IDS]
    return ids, who if kinds.is_git_who_choice(who) else blocks.GIT_WHO_DEFAULT


def team_each(roots: List[str]) -> "List[Optional[RepoTeamBlocks]]":
    """For each root, what its team shares (RepoTeamBlocks) and the person's own beside it; None where the team shares
    no blocks."""
    saved = saved_all()
    return [_team_of(_entry(saved, r)) for r in roots]


def _team_of(got: Mapping[str, object]) -> "Optional[RepoTeamBlocks]":
    team = obj(got.get("team"))
    (ids, who), (own_ids, own_who) = _held(team), _held(got)
    broken, on = team.get("broken") is True, got.get("team_on") is True
    if not ids and not broken:
        return None
    seen = _ids(got.get("team_seen"))
    return {
        "blocks": [b for b in blocks.IDS if b in ids],
        "git_who": who,
        "on": on,
        "new": [b for b in blocks.IDS if b in ids and b not in seen] if on else [],
        "broken": broken,
        "own": own_ids,
        "own_git_who": own_who,
    }


def standard(root: object, saved: Optional[Mapping[str, object]] = None) -> Optional[Standard]:
    """The checks the repo at root gets, as set_checks saved them; None until chosen for it, so your choice for every
    repo holds. A list that isn't one (a hand edit) is no checks. saved: the file, read once by a caller asking about
    many repos (saved_all)."""
    c = (
        (saved_all() if saved is None else saved).get(os.path.realpath(root))
        if isinstance(root, str) and root
        else None
    )
    if not isinstance(c, dict) or not any(k in c for k in STANDARD):
        return None
    return {"required": _ids(c.get("required")), "release": _ids(c.get("release"))}


def _ids(given: object) -> List[str]:
    """Check ids as set_checks writes them: a list of text, blank ones left out."""
    return [x for x in given if isinstance(x, str) and x] if isinstance(given, list) else []


def _commands(given: object) -> List[str]:
    """A choice's commands, as set_choice writes them: a list of text, blank ones left out."""
    return [x for x in given if isinstance(x, str) and x.strip()] if isinstance(given, list) else []


def near(path: str) -> Choices:
    """get() for a folder in no git checkout (a project that isn't a repo): what's saved for it, or for the nearest
    folder above it, up to the home folder, so Claude working in a folder inside the project has them too. Reads only
    Shabash's own file."""
    saved, home = saved_all(), os.path.realpath(os.path.expanduser("~"))
    cur = os.path.realpath(path or ".")
    while cur not in saved and cur != home and os.path.dirname(cur) != cur:
        cur = os.path.dirname(cur)
    return get(cur if cur in saved else "")


def _put(root: str, values: Mapping[str, object]) -> str:
    """Saves values among the repo at root's choices, keeping the rest; its real path, where they're kept."""
    return _change(root, lambda _got: values)


def _change(root: str, values: "Callable[[Mapping[str, object]], Mapping[str, object]]") -> str:
    """_put, of what values makes of the repo's choices as they are now, read in the same turn as the save."""
    with _SAVING:
        d = saved_all()
        real = os.path.realpath(root)
        was = obj(d.get(real))
        d[real] = {**was, **values(was)}
        _write(d)
    return real


_SAVING = threading.Lock()  # each save reads the file, changes it and writes it whole: a press and a refresh take turns


SAVED: "list[Callable[[], None]]" = []  # what runs after each save: in the app, the cloud's copy is sent (cloudinbox)


def _write(d: "Dict[str, object]") -> None:
    """Every repo's choices, as the one file they're kept in, then each of SAVED."""
    own.write_json(file(), d)
    for saved in SAVED:
        saved()


def set_choice(root: str, key: str, value: object) -> Choices:
    if key not in KEYS:
        raise ValueProblem(f"not a repo choice: {key}")
    if not (isinstance(value, list) and all(isinstance(x, str) for x in value)):
        raise ValueProblem(f"{key} is a list of commands")
    return get(_put(root, {key: [x.strip() for x in value if x.strip()]}))


def set_checks(root: str, required: List[str], release: List[str]) -> Optional[Standard]:
    """The checks the repo at root gets on every change (required) and before a release, by check id."""
    for v in (required, release):
        if not (isinstance(v, list) and all(isinstance(x, str) and x for x in v)):
            raise ValueProblem("checks are a list of check ids")
    return standard(_put(root, {"required": list(dict.fromkeys(required)), "release": list(dict.fromkeys(release))}))


def set_blocks(root: str, ids: object) -> Choices:
    """The blocks the person added for the repo at root, the whole list (an empty one turns them all off), each one of
    blocks.IDS; kept in the Workflow tab's order."""
    if not (isinstance(ids, list) and all(isinstance(x, str) for x in ids)):
        raise ValueProblem("blocks are a list of block ids")
    unknown = [x for x in ids if x not in blocks.IDS]
    if unknown:
        raise ValueProblem(f"not a block: {', '.join(unknown)}")
    return get(_put(root, {"blocks": [b for b in blocks.IDS if b in ids]}))  # ids: a list of block ids, checked above


def set_git_who(root: str, value: object) -> Choices:
    """How far the person lets their agent take git in the repo at root, the who-does-git block's value: one of
    blocks.LEVEL's keys (kinds.GIT_WHO_CHOICES)."""
    if not (isinstance(value, str) and value in blocks.LEVEL):
        raise ValueProblem(f"not a git choice: {value}")
    return get(_put(root, {"git_who": value}))


def set_team(root: str, found: "Optional[Mapping[str, object]]") -> None:
    """Keeps the team's blocks as read from the repo's .shabash/blocks.json (found), None where it has no such file, and
    {"broken": True} where it can't be read: what it said before stays then. Saved only when it changed, so the cloud's
    copy is sent only then, and never over a file that's there and can't be read, which is a ValueProblem: no press asked
    for this save, and it would take every repo's choices with it. A block the team took out is no longer seen, nor who-does-git once its value
    changed: each is new again."""
    with _SAVING:
        saved = own.read_dict(file())
        if saved is None and own.lexists(file()):
            raise ValueProblem(f"{file()} can't be read, so what the team changed isn't kept")
        d, real = saved or {}, os.path.realpath(root)
        got = obj(d.get(real))
        was = obj(got.get("team"))
        if found is None:
            now: "Dict[str, object]" = {}
        elif found.get("broken") is True:
            now = {**was, "broken": True}
        else:
            now = {k: found[k] for k in ("blocks", "git_who") if k in found}
        if now == was:
            return
        there = _ids(now.get("blocks"))
        if _held(now)[1] != _held(was)[1]:
            there = [b for b in there if b != "who-does-git"]
        d[real] = {**got, "team": now, "team_seen": [b for b in _ids(got.get("team_seen")) if b in there]}
        _write(d)


def use_team(root: str) -> Choices:
    """Use these: the team's blocks, as they are now and as the team changes them, hold for the person in this repo. Only
    those this build shows are seen: one it doesn't know is new in the build that does."""
    return get(_change(root, lambda got: {"team_on": True, "team_seen": _held(obj(got.get("team")))[0]}))


def see_team(root: str, ids: object) -> None:
    """The team's blocks the person has now seen, added to those before."""
    if not (isinstance(ids, list) and all(isinstance(x, str) and x in blocks.IDS for x in ids)):
        raise ValueProblem("blocks are a list of block ids")
    _change(root, lambda got: {"team_seen": list(dict.fromkeys([*_ids(got.get("team_seen")), *ids]))})


def turn_off(root: str) -> Choices:
    """Turn all off: no block holds for the person in this repo, their own or the team's, until they add one or press Use
    these again."""
    return get(_put(root, {"blocks": [], "team_on": False}))


def kind_set(saved: Mapping[str, object], paths: object) -> str | None:
    """The kind the person pressed for a project's folders (paths, as data.json lists them) in saved (saved_all):
    "team" where any of them says so, the stricter, else "own" where any does, else None: Shabash works it out."""
    got = set()
    for p in paths if isinstance(paths, list) else []:
        c = saved.get(os.path.realpath(p)) if isinstance(p, str) and p else None
        got.add(c.get("kind") if isinstance(c, dict) else None)
    return "team" if "team" in got else "own" if "own" in got else None


def set_kind(paths: List[str], kind: str | None) -> None:
    """Treat as mine ("own") or as a team's ("team") saved under each of a project's folders, or taken out (None),
    so the repo follows what Shabash works out again."""
    if kind is not None and kind not in KINDS:
        raise ValueProblem(f"not a kind of repo: {kind}")
    with _SAVING:
        d = saved_all()
        for p in paths:
            real = os.path.realpath(p)
            was = d.get(real)
            c: Dict[str, object] = dict(was) if isinstance(was, dict) else {}
            if kind is None:
                c.pop("kind", None)
            else:
                c["kind"] = kind
            if c:
                d[real] = c
            else:  # nothing left for the folder: no entry, so near() still finds a folder above it
                d.pop(real, None)
        _write(d)
