"""The person's own choices for each repo, kept on this Mac and never in the repo: anyone who can push to the
repo could write a committed file.

  get(root)                 {"checks": [command, ...]} for the repo at root
  near(path)                the same for a folder in no git checkout: its own, or the nearest folder above it with any
  set_choice(root, key, v)  saves one, from Settings or the rules map
  checks_left(root)         the earlier checks an open list can still name; forget_checks_left(root, gone) after
  set_checks(root, req, rel) the checks the repo gets on every change and before a release, from Workflow
  set_blocks(root, ids)     the blocks the person added for the repo (blocks.py), from Workflow
  set_git_who(root, value)  how far their agent takes git there, the who-does-git block's value, from the same tab
  set_merges(root, picks)   who merges PRs there, from the same tab
  merges_shown(roots)       who merges, as Setup's Who merges? shows it for all of these repos
  set_merges_each(roots, picks)  that screen's Continue
  own_merges(saved, root)   who merges there, the person's own pick or Setup's answer, before the team's blocks
  ticks_change(allowed, repos)  the ticked folders are about to change: a repo that leaves keeps Setup's answer as it is
  team_each(roots)          what each repo's team shares in its .shabash/blocks.json, beside the person's own, for that tab
  set_team(root, found)     the team's blocks as last read from the default branch (teamblocks.py)
  use_team(root)            Use these: the team's blocks hold for the person too, and follow the team's file from then on
  see_team(root, ids)       which of the team's blocks the person has seen, so a later one shows as new until then
  turn_off(root)            Turn blocks off: the person's own and the team's, for them only
  kind_set(saved, paths)    the kind pressed for a project's folders; set_kind(paths, kind) saves it, None takes it out
  broken()                  what Workflow says while that file can't be read
  file()                    where they're kept; Claude changing it is refused (before_tool.py)

  checks       the commands Claude runs after its last edit before a commit there (commitchecks.py)
  checks_left  [[command, ...], ...]: earlier commands for checks, whose Checks pass step an open list can still have
               (repo_rules.made_in): kept by the save that replaces them, in the same write, and forgotten once every
               open list of the repo has been rewritten since (listends). Emptying checks turns its block off,
               so after a catch-up that fails partway the step's words are known only from here
  checks_main  the commands Claude runs after its last edit before it merges a PR into the default branch there
               (a merge of origin's default branch in since needs only checks run after it: commitchecks.merge_held)
               (commitchecks.merge_held: the suite runs once, before main, not at every commit)
  blocks       the ids of the blocks the person added for the repo (blocks.IDS): every hook refusal of a commit, push,
               PR or merge holds only where its block is here (none until added), or in the team's once
               the person uses them: get() gives both, the one place every hook, note and cloud copy reads them. The
               two of blocks.BY_COMMANDS aren't kept: get() gives each where its commands are saved, and only there
               whatever an older build kept here or a team's file names
  team         {"blocks", "git_who", "broken"}: the team's, as last read; broken: its file there now can't be read, so
               what it said before that stays
  team_on      the person pressed Use these; nothing of the team's holds before
  team_seen    the team's blocks the person has seen since
  git_who      the who-does-git block's value (kinds.GIT_WHO_CHOICES), unset until picked (blocks.GIT_WHO_DEFAULT)
  merge_feature  who merges a PR into the feature branch, "agent" or "you" (kinds.MERGE_WHO_CHOICES)
  merge_main     the same for a merge into the default branch; each unset until picked (blocks.MERGE_DEFAULT)
  kind         "own" or "team", This repo is: Mine or A team's, under each folder of its project (gitwho.repo_kind)
  required     the ids of the checks this repo gets on every change, read by standard(); not there until chosen here,
               so your choice for every repo (checks.json's standard) holds: the Workflow tab sets the repo picked,
               nothing wider
  release      the same, before a release

Beside the repos, under SETUP and nowhere else, is the person's last answer to Setup's Who merges?: {merge_feature,
merge_main}; repos, the ones it was given for; and left, {a repo since unticked: the answer as it was then}. Without a
pick of its own, every ticked repo follows the answer, one added after Setup too, and an unticked one
keeps the answer it left with until it's ticked again (ticks_change); get() gives it as the repo's. A repo holds only what
was picked for it on Workflow (and what older builds' Setup saved there).

Kept in ~/.shabash/repo-choices.json by the repo's real path: its main checkout's, which every checkout of it reads
(gitplace.main_checkout, repotop.choices). Standard library, base, blocks, flags, kinds, own and reads only: the hooks
carry a copy (mac/build.sh).
"""

from __future__ import annotations
from base import (
    ValueProblem,
    ensure_object,
    shorten_home_path,
)  # ValueProblem: a failure whose words are for the person (base.Problem)

import os, threading

TYPE_CHECKING = False  # typing is for the type checker only: the hook before every tool step imports this
if TYPE_CHECKING:
    from typing import Callable, Dict, List, Mapping, Optional, TypedDict

    from kinds import GitWhoChoice, MergeWhoChoice
    from records_settings import RepoChoicesRepo, RepoTeamBlocks
    from records_chats import SetupMerging

    Choices = RepoChoicesRepo  # a repo's choices, as get() gives them; repotop names it too

    class Standard(TypedDict):
        """The checks a repo gets, by check id, as standard() gives them."""

        required: List[str]  # on every change
        release: List[str]  # before a release


import blocks, flags, kinds, own, reads

KEYS = ("checks", "checks_main")
MERGES = ("merge_feature", "merge_main")  # who merges each kind of PR (set_merges)
# what Setup's Who merges? starts at: who merges where nothing is picked: one default everywhere
MERGES_START = blocks.MERGE_DEFAULT
# who merges in a folder that's no repo the person ticked: their agent, both, so nothing is held there (rulebook.due:
# a chat there isn't Shabash's) and blocks.MERGE_DEFAULT is only for the repos Shabash was given; the cloud's copy is
# cloud_hook.mjs's NO_REPO
NO_REPO_MERGES: Dict[str, MergeWhoChoice] = {"merge_feature": "agent", "merge_main": "agent"}
SETUP = "setup"  # the file's key for Setup's answer on who merges: never a repo's, which is a whole path
STANDARD = ("required", "release")  # the checks the repo gets, by check id (set_checks)
KINDS = ("own", "team")  # what This repo is saves: Mine, or A team's


def file() -> str:
    return os.path.join(flags.home(), "repo-choices.json")


def saved_all() -> Dict[str, object]:
    """The whole file, read once by a caller that asks about many repos (kind_set)."""
    return own.read_dict(file()) or {}  # none yet, or cut off: no choices made


def broken() -> str:
    """What to say while the file is there and can't be read, so no choice in it holds on this Mac; "" otherwise."""
    if not own.lexists(file()) or own.read_dict(file()) is not None:
        return ""
    return f"{_cant_read()}, so none of your blocks, checks or merge choices hold on this Mac. {_TO_FIX}"


def _cant_read() -> str:
    return f"{shorten_home_path(file())} can't be read"


_TO_FIX = "Fix it, or delete it to start again."


def get_choices(root: object) -> Choices:
    """The choices for the repo at root; for no repo ("": a folder the person didn't tick), the defaults, with the file
    left unread, as nothing in it is about such a folder (_entry, _setup_for), and NO_REPO_MERGES."""
    if not (isinstance(root, str) and root):
        c = _of({}, "")
        c["merge_feature"], c["merge_main"] = NO_REPO_MERGES["merge_feature"], NO_REPO_MERGES["merge_main"]
        return c
    return _of(saved_all(), root)


def get_each(roots: List[str]) -> List[Choices]:
    """get() for each root, the file read once."""
    saved = saved_all()
    return [_of(saved, r) for r in roots]


def added_anywhere(block: str) -> bool:
    """Whether a block is added for any repo.

    By the person or by a team whose blocks they use, the file read once."""
    return any(block in c["blocks"] for c in get_each(list(saved_all())))


def checks_kept() -> List[List[str]]:
    """The commands kept to run before a commit, and those an open list can still name (checks_left), for each repo
    that has any saved, ticked or not."""
    return [
        c
        for x in saved_all().values()
        for c in (_commands(ensure_object(x).get("checks")), *_checks_left(ensure_object(x)))
    ]


def checks_left(root: str) -> List[List[str]]:
    """The earlier commands for checks whose step an open list of the repo at root can still have (checks_left)."""
    return _checks_left(_entry(saved_all(), root))


def _checks_left(d: Mapping[str, object]) -> List[List[str]]:
    """d's checks_left: each a list of commands, none empty."""
    given = d.get("checks_left")
    return [c for c in (_commands(x) for x in given) if c] if isinstance(given, list) else []


def forget_checks_left(root: str, gone: List[List[str]]) -> None:
    """Every open list of the repo at root was rewritten after these commands were left (listends), so none names them
    any more. One left since, by another save, stays. Written only when one goes."""
    if any(c in gone for c in checks_left(root)):
        _change(root, lambda was: {"checks_left": [c for c in _checks_left(was) if c not in gone]})


def _of(saved: Mapping[str, object], root: object) -> Choices:
    got = _entry(saved, root)
    mine, who = _held(got)
    feature, main = own_merges(saved, root)
    if got.get("team_on") is True:
        team, theirs = _held(ensure_object(got.get("team")))
        if "who-does-git" in team:  # both hold it: the stricter; only the team does: the team's
            who = blocks.both_allow(who, theirs) if "who-does-git" in mine else theirs
            if not blocks.agent_merges({"blocks": team, "git_who": theirs}, into_main=True):
                main = "you"  # the team's leaves main to the person, and a pick of their own never loosens the team's
        mine = [b for b in blocks.IDS if b in mine or b in team]
    commands = {k: _commands(got.get(k)) for k in KEYS}
    on = {
        b for b, k in blocks.BY_COMMANDS.items() if commands[k]
    }  # Checks to run first: typed is on (blocks.BY_COMMANDS)
    return {
        "checks": commands["checks"],
        "checks_main": commands["checks_main"],
        "blocks": [b for b in blocks.IDS if b in mine or b in on],
        "git_who": who,
        "merge_feature": feature,
        "merge_main": main,
    }


def _entry(saved: Mapping[str, object], root: object) -> Mapping[str, object]:
    """What's kept for the repo at root, {} for none."""
    return ensure_object(saved.get(os.path.realpath(root))) if isinstance(root, str) and root else {}


def _held(d: Mapping[str, object]) -> "tuple[List[str], GitWhoChoice]":
    """The blocks d names and its who-does-git value, the person's or the team's: a block a newer build named isn't held
    here, and a value it saved, or a hand edit, is the default (blocks.who_of reads it only with the block added). Nor
    is one of blocks.BY_COMMANDS, which the commands alone turn on (_of)."""
    who = d.get("git_who")
    ids = [b for b in _ids(d.get("blocks")) if b in blocks.IDS and b not in blocks.BY_COMMANDS]
    return ids, who if kinds.is_git_who_choice(who) else blocks.GIT_WHO_DEFAULT


def _merges(d: Mapping[str, object]) -> "tuple[Optional[MergeWhoChoice], Optional[MergeWhoChoice]]":
    """The person's own picks in d of who merges into the feature branch and into main. One not picked, a newer build's
    value or a hand edit: None, so who merges is blocks.MERGE_DEFAULT's (blocks.agent_merges)."""
    feature, main = d.get("merge_feature"), d.get("merge_main")
    return feature if kinds.is_merge_who_choice(feature) else None, main if kinds.is_merge_who_choice(main) else None


def own_merges(
    saved: Mapping[str, object], root: object
) -> "tuple[Optional[MergeWhoChoice], Optional[MergeWhoChoice]]":
    """Who merges into the feature branch and into main at root, in saved (the whole file): the repo's own pick, else
    Setup's answer there (_setup_for). Where the repo's own who-does-git is added with a value other than "all", which
    left main to the person before who merges was its own choice, Setup's Your agent doesn't loosen it; its You holds
    whatever who-does-git says."""
    got = _entry(saved, root)
    feature, main = _merges(got)
    if (feature and main) or not setup_answered(saved):
        return feature, main
    setup_feature, setup_main = _merges(_setup_for(saved, root))
    mine, who = _held(got)
    if setup_main == "agent" and blocks.who_of({"blocks": mine, "git_who": who}) not in (None, "all"):
        setup_main = None
    return feature or setup_feature, main or setup_main


def _setup_for(saved: Mapping[str, object], root: object) -> Mapping[str, object]:
    """Setup's answer on who merges for the repo at root: as it was when the repo was unticked, else as it is now; {} for
    a folder the question isn't about, neither a repo it was answered for nor a ticked one."""
    if not isinstance(root, str) or not root:
        return {}
    real, left = os.path.realpath(root), _left(saved)
    if real in left and not flags.ticked(root, "git"):
        return ensure_object(left[real])
    return ensure_object(saved.get(SETUP)) if real in _asked(saved) or _ticked_repo(root) else {}


def _left(saved: Mapping[str, object]) -> Mapping[str, object]:
    """Setup's answer as each repo since unticked had it, in saved (the whole file), by the repos' real paths."""
    return ensure_object(ensure_object(saved.get(SETUP)).get("left"))


def ticks_change(allowed: object, repos: "Callable[[], List[str]]") -> None:
    """The ticked folders are about to be saved as allowed (folders.allowed), the old ones still in the settings file:
    each repo that leaves keeps Setup's answer as it is now, as Setup's and not as a pick of its own, and one that's
    ticked again follows Setup. repos: the repos in the old folders, asked for only once Setup was answered. Where this
    file can't be read nothing in it holds, and it's left as it is."""
    with _SAVING:
        d = saved_all()
        if not setup_answered(d):
            return
        was = d[SETUP]
        _keep_left(d, [r for r in repos() if _setup_for(d, r)], lambda r: flags.in_folders(r, allowed))
        if d[SETUP] != was:
            _write(d)


def _keep_left(d: "Dict[str, object]", followed: List[str], ticked: "Callable[[str], bool]") -> None:
    """Brings d's record of the repos that left (_left) up to ticked: followed, the repos that had Setup's answer until
    now, take it as it is, and so does one the answer was given for that has no record (a settings file lost or changed by
    hand)."""
    left, now = dict(_left(d)), {os.path.realpath(r) for r in followed}
    feature, main = _merges(ensure_object(d.get(SETUP)))
    for r in {*left, *_asked(d), *now}:
        if ticked(r):
            left.pop(r, None)
        elif r in now or r not in left:
            left[r] = {"merge_feature": feature, "merge_main": main}
    d[SETUP] = {**ensure_object(d.get(SETUP)), "left": left}


def _asked(saved: Mapping[str, object]) -> List[str]:
    """The repos Setup's Who merges? was answered for, in saved (the whole file), by their real paths."""
    return _ids(ensure_object(saved.get(SETUP)).get("repos"))


def _ticked_repo(root: object) -> bool:
    """Whether root is the top of a git checkout in a folder the person ticked: its .git looked for by name."""
    if not isinstance(root, str) or not flags.ticked(root, "git"):
        return False
    return reads.exists(os.path.join(root, ".git"), "git")


def setup_answered(saved: Mapping[str, object]) -> bool:
    """Whether saved (the whole file) has Setup's answer on who merges, which a repo with nothing saved follows."""
    return any(_merges(ensure_object(saved.get(SETUP))))


def team_each(roots: List[str]) -> "List[Optional[RepoTeamBlocks]]":
    """For each root, what its team shares (RepoTeamBlocks) and the person's own beside it; None where the team shares
    no blocks."""
    saved = saved_all()
    return [_team_of(_entry(saved, r)) for r in roots]


def _team_of(got: Mapping[str, object]) -> "Optional[RepoTeamBlocks]":
    team = ensure_object(got.get("team"))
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
    """get() for a folder in no git checkout (a project that isn't a repo), or one no longer ticked: what's saved for it,
    or for the nearest folder above it, up to the home folder, so Claude working in a folder inside the project has them
    too."""
    saved, home = saved_all(), os.path.realpath(os.path.expanduser("~"))
    known = {*saved, *_asked(saved), *_left(saved)}
    cur = os.path.realpath(path or ".")
    while cur not in known and cur != home and os.path.dirname(cur) != cur:
        cur = os.path.dirname(cur)
    return _of(saved, cur if cur in known else "")


def _put(root: str, values: Mapping[str, object]) -> str:
    """Saves values among the repo at root's choices, keeping the rest; its real path, where they're kept."""
    return _change(root, lambda _was: values)


def _to_save() -> Dict[str, object]:
    """The whole file, for a save to change and write back. One that's there and can't be read is a ValueProblem: written
    over, it would take every other repo's choices with it."""
    if broken():
        raise ValueProblem(f"{_cant_read()}, so nothing was saved. {_TO_FIX}")
    return saved_all()


def _change(root: str, values: "Callable[[Mapping[str, object]], Mapping[str, object]]") -> str:
    """_put, of what values makes of the repo's choices as they are now, read in the same turn as the save."""
    with _SAVING:
        d = _to_save()
        real = os.path.realpath(root)
        was = ensure_object(d.get(real))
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
    now = [x.strip() for x in value if x.strip()]
    return get_choices(_change(root, lambda was: {key: now, **_leaves(was, key, now)}))


def _leaves(was: Mapping[str, object], key: str, now: List[str]) -> Dict[str, object]:
    """What a save of key's commands as now adds to checks_left: the checks they replace, which the open lists name
    until listends has rewritten each. checks_main names no step."""
    old, kept = _commands(was.get(key)), _checks_left(was)
    if key != "checks" or not old or old == now or old in kept:
        return {}
    return {"checks_left": [*kept, old]}


def set_checks(root: str, required: List[str], release: List[str]) -> Optional[Standard]:
    """The checks the repo at root gets on every change (required) and before a release, by check id."""
    for v in (required, release):
        if not (isinstance(v, list) and all(isinstance(x, str) and x for x in v)):
            raise ValueProblem("checks are a list of check ids")
    return standard(_put(root, {"required": list(dict.fromkeys(required)), "release": list(dict.fromkeys(release))}))


def set_blocks(root: str, ids: object) -> Choices:
    """The blocks the person added for the repo at root, the whole list (an empty one turns them all off), each one of
    blocks.IDS; kept in the Workflow tab's order. One of blocks.BY_COMMANDS isn't kept: the commands saved for it say
    whether it's on (_of), so the page may send it as get() gave it."""
    if not (isinstance(ids, list) and all(isinstance(x, str) for x in ids)):
        raise ValueProblem("blocks are a list of block ids")
    unknown = [x for x in ids if x not in blocks.IDS]
    if unknown:
        raise ValueProblem(f"not a block: {', '.join(unknown)}")
    kept = [
        b for b in blocks.IDS if b in ids and b not in blocks.BY_COMMANDS
    ]  # ids: a list of block ids, checked above
    return get_choices(_put(root, {"blocks": kept}))


def set_git_who(root: str, value: object) -> Choices:
    """How far the person lets their agent take git in the repo at root, the who-does-git block's value: one of
    blocks.LEVEL's keys (kinds.GIT_WHO_CHOICES)."""
    if not (isinstance(value, str) and value in blocks.LEVEL):
        raise ValueProblem(f"not a git choice: {value}")
    return get_choices(_put(root, {"git_who": value}))


def set_merges(root: str, picks: Mapping[str, object]) -> Choices:
    """Who merges PRs in the repo at root, as the person picked it: picks has one or both of MERGES, each one of
    kinds.MERGE_WHO_CHOICES."""
    _merges_checked(picks)
    if not picks:
        raise ValueProblem("not who merges: nothing picked")
    return get_choices(_put(root, picks))


def _merges_checked(picks: Mapping[str, object]) -> None:
    wrong = [f"{k} {v}" for k, v in picks.items() if k not in MERGES or not kinds.is_merge_who_choice(v)]
    if wrong:
        raise ValueProblem(f"not who merges: {', '.join(wrong)}")


def merges_shown(roots: List[str]) -> SetupMerging:
    """Who merges, as one answer for all these repos: for each of MERGES who does in each, as the holds have it
    (blocks.agent_merges), and None where two differ (Varies by repo); MERGES_START with no repos."""
    each = get_each(roots)
    return {
        "merge_feature": _one_answer([_merger(c, into_main=False) for c in each], MERGES_START["merge_feature"]),
        "merge_main": _one_answer([_merger(c, into_main=True) for c in each], MERGES_START["merge_main"]),
    }


def _merger(c: Choices, into_main: bool) -> MergeWhoChoice:
    """Who merges one kind of PR in a repo with these choices."""
    return "agent" if blocks.agent_merges(c, into_main) else "you"


def _one_answer(each: "List[MergeWhoChoice]", start: MergeWhoChoice) -> "Optional[MergeWhoChoice]":
    """The answer every repo gives, start where there's none, None where two differ."""
    said = set(each) or {start}
    return said.pop() if len(said) == 1 else None


def set_merges_each(roots: List[str], picks: Mapping[str, object]) -> None:
    """Setup's Continue on Who merges?: the answer, kept under SETUP alone, which every ticked repo without a pick of its
    own follows, now or added later. A choice the person picked there (picks: none, one or both of MERGES) is every one
    of these repos', so a pick of their own that says otherwise comes out; one that says the same stays, since it can
    allow what Setup's answer alone doesn't (own_merges). One they left alone changes nothing: their last answer here
    stays, and the first time it's what the screen showed (merges_shown), or where it varies, starts at. One write for them
    all; no repo, no question, nothing saved."""
    _merges_checked(picks)
    if not roots:
        return
    with _SAVING:
        d, shown = _to_save(), merges_shown(roots)
        last_feature, last_main = _merges(ensure_object(d.get(SETUP)))
        asked = {os.path.realpath(r) for r in roots}
        if last_feature or last_main:  # an unticked repo keeps the answer that's about to change
            _keep_left(d, [], lambda r: r in asked or flags.ticked(r, "git"))
        d[SETUP] = {
            "merge_feature": picks.get("merge_feature")
            or last_feature
            or shown["merge_feature"]
            or MERGES_START["merge_feature"],
            "merge_main": picks.get("merge_main") or last_main or shown["merge_main"] or MERGES_START["merge_main"],
            "repos": sorted({*_asked(d), *asked}),
            "left": _left(d),
        }
        for root in roots:
            _keep(d, root, {k: v for k, v in _entry(d, root).items() if picks.get(k, v) == v})
        _write(d)


def _keep(d: "Dict[str, object]", root: str, values: Mapping[str, object]) -> None:
    """values as all that's kept for the folder at root in d, the whole file; none left, no entry, so near() still finds
    a folder above it."""
    if values:
        d[os.path.realpath(root)] = values
    else:
        d.pop(os.path.realpath(root), None)


def set_team(root: str, found: "Optional[Mapping[str, object]]") -> None:
    """Keeps the team's blocks as read from the repo's .shabash/blocks.json (found), None where it has no such file, and
    {"broken": True} where it can't be read: what it said before stays then. Saved only when it changed, so the cloud's
    copy is sent only then. A block the team took out is no longer seen, nor who-does-git once its value changed: each is
    new again."""
    with _SAVING:
        d, real = _to_save(), os.path.realpath(root)
        got = ensure_object(d.get(real))
        was = ensure_object(got.get("team"))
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
    return get_choices(
        _change(root, lambda got: {"team_on": True, "team_seen": _held(ensure_object(got.get("team")))[0]})
    )


def see_team(root: str, ids: object) -> None:
    """The team's blocks the person has now seen, added to those before."""
    if not (isinstance(ids, list) and all(isinstance(x, str) and x in blocks.IDS for x in ids)):
        raise ValueProblem("blocks are a list of block ids")
    _change(root, lambda got: {"team_seen": list(dict.fromkeys([*_ids(got.get("team_seen")), *ids]))})


def turn_off(root: str) -> Choices:
    """Turn blocks off: no block holds for the person in this repo, their own or the team's, until they add one or press Use
    these again."""
    return get_choices(_put(root, {"blocks": [], "team_on": False}))


def kind_set(saved: Mapping[str, object], paths: object) -> str | None:
    """The kind the person pressed for a project's folders (paths, as data.json lists them) in saved (saved_all):
    "team" where any of them says so, the stricter, else "own" where any does, else None: Shabash works it out."""
    got = set()
    for p in paths if isinstance(paths, list) else []:
        c = saved.get(os.path.realpath(p)) if isinstance(p, str) and p else None
        got.add(c.get("kind") if isinstance(c, dict) else None)
    return "team" if "team" in got else "own" if "own" in got else None


def set_kind(paths: List[str], kind: str | None) -> None:
    """This repo is: Mine ("own") or A team's ("team"), saved under each of a project's folders, or taken out (None),
    so the repo follows what Shabash works out again."""
    if kind is not None and kind not in KINDS:
        raise ValueProblem(f"not a kind of repo: {kind}")
    with _SAVING:
        d = _to_save()
        for p in paths:
            rest = {k: v for k, v in _entry(d, p).items() if k != "kind"}
            _keep(d, p, rest if kind is None else {**rest, "kind": kind})
        _write(d)
